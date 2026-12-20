use laravel::{Application, model::model};

#[model]
pub struct Record {
    pub id: i64,
    pub name: String,
}

pub fn store(name: String) -> String {
    let path = std::env::var("LARABIND_TEST_DB").expect("missing test database");
    let runtime = tokio::runtime::Builder::new_current_thread().enable_all().build().unwrap();
    runtime.block_on(async {
        let app = Application::configure()
            .for_testing(env!("CARGO_MANIFEST_DIR"))
            .with_env("DATABASE_URL", format!("sqlite://{path}"))
            .with_env("DB_CONNECTION", "sqlite")
            .create();
        app.scope(async || {
            let connection = laravel::db::default_connection().expect("SQLite connection");
            let result = async {
                let saved = Record::create().name(name).await?;
                Record::find(saved.id).await
            }.await;
            // Drop only signals the SQLite worker. Join it before returning
            // control to a different SQLite implementation in this process.
            connection.close().await;
            result.expect("record operation").expect("saved record").name
        }).await
    })
}

laravel::db::migrations!(fn migrations = "migrations");

pub fn migrate_owned() -> i64 {
    let path = std::env::var("LARABIND_TEST_DB").expect("missing test database");
    let runtime = tokio::runtime::Builder::new_current_thread().enable_all().build().unwrap();
    runtime.block_on(async {
        let app = Application::configure()
            .for_testing(env!("CARGO_MANIFEST_DIR"))
            .with_env("DATABASE_URL", format!("sqlite://{path}.rust"))
            .with_env("DB_CONNECTION", "sqlite")
            .create();
        app.scope(async || {
            let connection = laravel::db::default_connection().expect("SQLite connection");
            let plan = migrations();
            let runner = laravel_database::db::migrations::Migrator {
                connection: connection.clone(),
                migrations: &plan,
            };
            let result = runner.migrate(|_| {}).await;
            connection.close().await;
            result.expect("migration failed") as i64
        }).await
    })
}

mod generated { include!(env!("LARABIND_RUST_EXPORTS")); }
