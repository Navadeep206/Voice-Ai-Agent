# Testing

Run the isolated agent, graph, persistence-boundary, and fake-model suite with:

```sh
python -m unittest discover -s tests -v
```

The database bootstrap checks are opt-in because they create and remove test
resources. Use a disposable PostgreSQL database whose name contains `test` and
a disposable MongoDB database whose name contains `test`; do not point these
variables at the application databases:

```sh
export SHRAMII_TEST_POSTGRES_DSN='postgresql://.../shramii_test'
export SHRAMII_TEST_MONGODB_URI='mongodb://...'
export SHRAMII_TEST_MONGODB_DATABASE='shramii_test'
python -m unittest tests.test_database_schema_integration -v
```

The PostgreSQL test creates a temporary schema, executes `postgres.sql` and
`demo_seed.sql`, checks seeded visits, and drops that schema. The MongoDB test
executes `mongo.js` with `mongosh`, verifies its indexes, and drops the named
test database. The MongoDB check requires `mongosh` on `PATH`.
