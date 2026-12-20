package models

import (
	"context"
	"net/url"
	"os"

	"go.laravel.com/db"
	"go.laravel.com/db/sqlite"
	"go.laravel.com/model"
)

type Record struct {
	ID   int64
	Name string
}

func Store(name string) string {
	path := os.Getenv("LARABIND_TEST_DB")
	if path == "" {
		panic("missing test database")
	}
	uri := url.URL{Scheme: "sqlite", Path: path}
	conn, err := db.Open(db.Config{URL: uri.String()}, sqlite.Driver)
	if err != nil {
		panic("open")
	}
	defer conn.Close()
	ctx := conn.Context(context.Background())
	entry := Record{Name: name}
	if err := model.Create(ctx, &entry); err != nil {
		panic("create")
	}
	found, err := model.Find[Record](ctx, entry.ID)
	if err != nil {
		panic("find")
	}
	return found.Name
}

func MigrateOwned() int64 {
	path := os.Getenv("LARABIND_TEST_DB")
	if path == "" {
		panic("missing test database")
	}
	uri := url.URL{Scheme: "sqlite", Path: path + ".go"}
	conn, err := db.Open(db.Config{URL: uri.String()}, sqlite.Driver)
	if err != nil {
		panic("open")
	}
	defer conn.Close()
	plan := db.Migrator{DB: conn, Migrations: []db.Migration{{
		Name: "2026_12_20_000001_create_go_items",
		Run: func(ctx context.Context) error {
			_, err := db.Exec(ctx, "CREATE TABLE go_items (id INTEGER PRIMARY KEY, label TEXT NOT NULL)")
			return err
		},
	}}}
	n, err := plan.Migrate(context.Background())
	if err != nil {
		panic("migration failed")
	}
	return int64(n)
}
