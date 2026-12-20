//! Explicit LaraBind discovery opt-outs.
use proc_macro::TokenStream;

/// Exclude an item from discovery without changing Rust's own code or visibility.
#[proc_macro_attribute]
pub fn ignore(args: TokenStream, item: TokenStream) -> TokenStream {
    if args.is_empty() {
        item
    } else {
        "compile_error!(\"larabind::ignore takes no arguments\");".parse().unwrap()
    }
}
