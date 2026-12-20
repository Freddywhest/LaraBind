mod larabind_imports {
    include!(env!("LARABIND_RUST_IMPORTS"));
}
// A consumer only needs imports. Provider crates also keep the
// wizard-generated export module in their own crate root.

pub struct PriceSummary {
    pub total_cents: i64,
    pub label: String,
}

impl PriceSummary {
    pub fn with_surcharge(&self, extra: i64) -> i64 {
        self.total_cents + extra
    }
}

// This private helper needs the live Call supplied by a native dispatcher.
// These aliases are from tests/bindings/fixture/project.json.
fn invoke_imports(call: &larabind_rust_adapter::Call<'_>)
    -> Result<Vec<i64>, larabind_rust_adapter::binding::BindingError>
{
    let value = larabind_imports::php_Demo_MathService_Instance(call, 2)?;
    larabind_imports::go_larabind_local_binding_fixture_app_Reverse(call, vec![1, value])
}
