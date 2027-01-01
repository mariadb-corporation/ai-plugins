---
name: mariadb-laravel-go
description: "MariaDB in a Laravel for Go application (go.laravel.com): the mariadb:// URL and the MySQL driver package, migrations, MariaDB-specific SQL, vector columns, VECTOR INDEX and similarity search with db.Vector. Use when setting up, writing or debugging a Laravel Go application on MariaDB."
---

# MariaDB with Laravel for Go

For the Go framework (`go.laravel.com`), not Laravel PHP — for PHP see
`mariadb-laravel-connector`. Laravel for Go is in beta: APIs may change before 1.0. Checked
with **v0.7.0** (Go 1.27) on MariaDB 12.3. Assume MariaDB 11.8 (LTS) if not told.

## Connect

MariaDB uses the MySQL driver package, but its own URL scheme. List the driver in
`bootstrap/app.go`; the application stops at startup if no listed driver handles the URL:

```go
import (
	laravel "go.laravel.com"
	"go.laravel.com/db"
	"go.laravel.com/db/mysql"
)

func Options() laravel.Options {
	return laravel.Options{
		// ...
		Drivers: []db.Driver{mysql.Driver},
	}
}
```

```ini
DATABASE_URL=mariadb://app:secret@127.0.0.1:3306/laravel
```

**Never use `mysql://` for a MariaDB server.** The scheme selects the SQL dialect. With
`mysql://`, vectors and `InsertReturning` return an error, and upserts use MySQL's row alias,
which MariaDB rejects. `db.From(ctx).Dialect()` returns `db.MariaDB` when the URL is right.

Percent-encode special characters in the password (`p@ss` → `p%40ss`). Driver options go in the
query string, for example `?tls=true&timeout=5s`.

## What differs on MariaDB

- `InsertReturning` and `DeleteReturning` work. `UpdateReturning` does not.
- `table.UUID()` creates `char(36)`, not MariaDB's native `uuid` type.
- DDL commits the transaction, so a failed migration can stay half applied: keep one table
  change per migration.
- **Retry transactions.** From 11.8, a read in a transaction can fail with error 1020 (record
  changed) and MariaDB rolls the whole transaction back, for example when
  `model.FirstOrCreate` loses a race. `db.TransactionWithAttempts(ctx, 3, fn)` retries it.
- **`Nullable()` on a generated column fails** with error 1064 in v0.7.0
  ([go-framework#1052](https://github.com/laravel/go-framework/issues/1052)). On MariaDB leave
  `Nullable()` out: generated columns accept NULL anyway.

## Vector column and index

Requires MariaDB 11.7+ (11.8 LTS recommended). No extension is needed:
`schema.EnsureVectorExtension(ctx)` does nothing on MariaDB, so shared migrations can keep it.

```go
func createDocumentsTable(ctx context.Context) error {
	return schema.Create(ctx, "documents", func(table *schema.Blueprint) {
		table.ID()
		table.Integer("tenant_id").Index()
		table.String("title")
		table.Vector("embedding", 1536)
	})
}
```

`table.Vector("embedding", 1536).Index()` and `table.VectorIndex("embedding")` add a cosine
index **without an `M`**, so the server's `mhnsw_default_m` applies (6 by default). There is no
option for it. For better recall, create the index with SQL in a second migration:

```go
func indexDocumentsEmbedding(ctx context.Context) error {
	_, err := db.Exec(ctx, "alter table documents add vector index "+
		"documents_embedding_vectorindex (embedding) M=16 DISTANCE=cosine")

	return err
}
```

- The indexed column must be `NOT NULL`, with one vector index per table. `.Nullable().Index()`
  fails with error 1252.
- For a bulk import, load the rows first and add the index after.

See the pitfalls of `mariadb-laravel-vector` for the measured effect of `M` and of load order:
they are server behavior and apply here too.

## Store and search

```go
type Document struct {
	ID        int64
	Title     string
	Embedding db.Vector
}

err := db.Table("documents").Insert(ctx, db.Values{
	"tenant_id": 1, "title": "Napa Valley", "embedding": db.Vector(embedding),
})

// Closest rows, whatever their similarity...
documents, err := db.Table("documents").
	WhereEq("tenant_id", 1).
	OrderByVectorDistance("embedding", db.Vector(query)).
	Limit(10).
	Get[Document](ctx)

// Only rows with a cosine similarity of at least 0.4, closest first...
documents, err = db.Table("documents").
	WhereVectorSimilarTo("embedding", db.Vector(query), 0.4).
	Limit(10).
	Get[Document](ctx)
```

Both use the vector index when the query has a `Limit`. Both also accept a plain string, which
the AI SDK embeds first (an embeddings provider must be configured). To give an agent a search
tool, use `ai.SimilaritySearch[Document]("documents", "embedding")`.

## Pitfalls

- **Check the dimensions of the query vector.** With a wrong number of dimensions the distance
  is NULL: `OrderByVectorDistance` returns **unrelated rows without an error**, and
  `WhereVectorSimilarTo` returns no rows. Only inserts are rejected.
- **Index the filter columns.** Without a normal index on `tenant_id`, MariaDB can keep the
  vector index for a very selective filter, which is slow and can miss rows
  ([MDEV-33412](https://jira.mariadb.org/browse/MDEV-33412)). There is no index-hint method.
- **Exact search is slow with `vec_fromtext(?)`.** The query builder sends the vector as text,
  and MariaDB converts it again for every row
  ([MDEV-42201](https://jira.mariadb.org/browse/MDEV-42201), not fixed as of 30 Dec 2026). On
  10,000 random 768-dimension vectors without a vector index, on one laptop, it took 575 ms
  against 10 ms with a binary literal. When a query cannot use the vector index, build the
  literal from floats only:

```go
func vectorLiteral(v db.Vector) string {
	b := make([]byte, 0, len(v)*4)
	for _, f := range v {
		b = binary.LittleEndian.AppendUint32(b, math.Float32bits(f))
	}

	return "x'" + hex.EncodeToString(b) + "'"
}

documents, err := db.Table("documents").
	OrderByRaw("vec_distance_cosine(embedding, " + vectorLiteral(query) + ")").
	Limit(10).
	Get[Document](ctx)
```

- **Do not `SET` a session variable with `db.Exec` and use it in the next query.** Queries come
  from a pool and can run on different connections. Use the literal above, or run both in one
  `db.Transaction`.
- **Cosine only.** For `VEC_DISTANCE_EUCLIDEAN`, use `OrderByRaw` and a `DISTANCE=euclidean` index.

## Related skills

- `mariadb-laravel-vector` — measured advice on `M`, filters and bulk loads (PHP examples).
- `mariadb-laravel-rust` / `mariadb-laravel-connector` — the Rust and PHP frameworks.
- `mariadb-vector` / `mariadb-vector-functions` — the server-side reference.
