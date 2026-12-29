//! The app itself, tested by the pages in its window.
//!
//! Nothing inside the app helps the tests. A stand-in for the gateway serves a page that tries
//! things out and sends back what it finds. Windows open on your screen while this runs, so
//! leave the keyboard and the mouse alone: what you press goes to them.
//!
//! The tests in `hands` press things from outside, for which your terminal needs the
//! Accessibility permission. Run them with `cargo test --test native -- --include-ignored`.
#![cfg(target_os = "macos")]
#![allow(clippy::unwrap_used)]

mod commands;
mod gateway;
mod hands;
mod navigation;
mod popups;
mod session;
mod world;
