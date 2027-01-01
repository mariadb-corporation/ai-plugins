---
name: mariadb-laravel-rust
description: "MariaDB in a Laravel for Rust application (the laravel-rust crate): the mariadb:// URL and the database-mysql feature, migrations, MariaDB-specific SQL, vector columns, VECTOR INDEX and similarity search with db::Vector. Use when setting up, writing or debugging a Laravel Rust application on MariaDB."
---

# MariaDB with Laravel for Rust

For the Rust framework (crate `laravel-rust`, imported as `laravel`), not Laravel PHP — for PHP
see `mariadb-laravel-connector`. Laravel for Rust is in beta: APIs may change before 1.0.
Checked with **0.7.0** on MariaDB 12.3. Assume MariaDB 11.8 (LTS) if not told.

## Connect

MariaDB uses the `database-mysql` Cargo feature, but its own URL scheme:

```shell
cargo add laravel-rust --features database-mysql
```

`DB_CONNECTION` is the name of a connection in `src/config/database.rs`, and the scheme of
`DATABASE_URL` selects the SQL dialect:

```ini
DATABASE_URL=mariadb://app:secret@127.0.0.1:3306/laravel
```

**Never use `mysql://` for a MariaDB server.** With it, vectors return an error, UUID columns
become `char(36)` instead of MariaDB's native `uuid`, and upserts use MySQL's row alias, which
MariaDB rejects. `connection.driver()` returns `Driver::MariaDb` when the URL is right.

Driver options go in the query string, for example `?ssl-mode=REQUIRED`.

## What differs on MariaDB

- `RETURNING` works on `INSERT` and `DELETE`, not on `UPDATE`.
- DDL commits the transaction, so a failed migration can stay half applied: keep one table
  change per migration file.
- **Retry transactions.** From 11.8, a read in a transaction can fail with error 1020 (record
  changed) and MariaDB rolls the whole transaction back. `db::transaction_with_attempts(3, ..)`
  retries it, like a deadlock.

## Vector column and index

Requires MariaDB 11.7+ (11.8 LTS recommended). No extension is needed, and
`ensure_vector_extension()` **returns an error on MariaDB**. Guard it in shared migrations:

```rust
use laravel::db::{Driver, Transaction};

pub async fn migrate(tx: &mut Transaction<'_>) -> laravel::Result<()> {
    if tx.driver() == Driver::Postgres {
        tx.schema().ensure_vector_extension().await?;
    }

    tx.schema()
        .create("documents", |table| {
            table.id();
            table.integer("tenant_id").index();
            table.string("title");
            table.vector("embedding", 1536);
        })
        .await
}
```

`table.vector("embedding", 1536).index()` and `table.vector_index("embedding")` add a cosine
index **without an `M`**, so the server's `mhnsw_default_m` applies (6 by default). There is no
option for it. For better recall, create the index with SQL in a second migration:

```rust
use laravel::db::{self, Transaction};

pub async fn migrate(tx: &mut Transaction<'_>) -> laravel::Result<()> {
    db::query!(
        tx,
        "alter table documents add vector index documents_embedding_vectorindex (embedding)
         M=16 DISTANCE=cosine"
    )
    .statement()
    .await?;

    Ok(())
}
```

- The indexed column must be `NOT NULL`, with one vector index per table. `.nullable().index()`
  fails with error 1252.
- For a bulk import, load the rows first and add the index after.

See the pitfalls of `mariadb-laravel-vector` for the measured effect of `M` and of load order:
they are server behavior and apply here too.

## Store and search

```rust
use laravel::db::{self, col, values};

#[derive(db::FromRow)]
pub struct Document {
    pub id: i64,
    pub title: String,
}

db::table("documents")
    .insert(values! { tenant_id: 1, title: "Napa Valley", embedding: db::vector(&embedding) })
    .await?;

// Uses the vector index, on 0.7.0 too: bind a `db::Vector` in a raw ordering...
let query = db::Vector::from(query); // from a Vec<f32>

let documents: Vec<Document> = db::table("documents")
    .select(("id", "title"))
    .filter(col("tenant_id").eq(1))
    .order_by(db::raw!("vec_distance_cosine(embedding, {query})"))
    .limit(10)
    .get()
    .await?;

// Only rows with a cosine similarity of at least 0.4, closest first...
let documents: Vec<Document> = db::table("documents")
    .select(("id", "title"))
    .similar_to("embedding", &query, 0.4)
    .limit(10)
    .get()
    .await?;
```

`similar_to` also accepts a plain string, which the AI SDK embeds first (`ai` feature and an
embeddings provider). To give an agent a search tool, use
`tools::similarity_search(Document::embedding)`.

## Which queries use the vector index

MariaDB uses a vector index only when `ORDER BY` starts with the bare distance. The query builder
puts `distance is null` first, which forces a full scan:

| Ordering | 0.7.0 | `0.x` after 0.7.0 |
| --- | --- | --- |
| `similar_to(..)` | full scan | vector index ([#1656](https://github.com/laravel/rust-framework/pull/1656)) |
| `order_by(col("embedding").cosine_distance(..))` | full scan | full scan |
| `order_by(db::raw!("vec_distance_cosine(embedding, {query})"))` | vector index | vector index |

On 3,000 random 768-dimension vectors with an `M=16` index, on one laptop, the full scans took
about 320 ms and the queries that use the index 1 to 2 ms.

The raw ordering also helps without a vector index (about 20 ms against 320 ms). A bound
`db::Vector` is sent as binary, while the query builder sends text that MariaDB converts again for
every row ([MDEV-42201](https://jira.mariadb.org/browse/MDEV-42201), not fixed as of 30 Dec 2026).

## Pitfalls

- **Check the dimensions of the query vector.** With a wrong number of dimensions the distance
  is NULL: an ordering by distance returns **unrelated rows without an error**, and `similar_to`
  returns no rows. Only inserts are rejected.
- **Index the filter columns.** Without a normal index on `tenant_id`, MariaDB can keep the
  vector index for a very selective filter, which is slow and can miss rows
  ([MDEV-33412](https://jira.mariadb.org/browse/MDEV-33412)). There is no index-hint method.
- **Do not `SET` a session variable and use it in the next query.** Queries come from a pool and
  can run on different connections. Run both in one transaction.
- **Cosine only.** For `VEC_DISTANCE_EUCLIDEAN`, use `db::raw!` and a `DISTANCE=euclidean` index.

## Related skills

- `mariadb-laravel-vector` — measured advice on `M`, filters and bulk loads (PHP examples).
- `mariadb-laravel-go` / `mariadb-laravel-connector` — the Go and PHP frameworks.
- `mariadb-vector` / `mariadb-vector-functions` — the server-side reference.
