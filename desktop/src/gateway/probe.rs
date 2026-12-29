//! Telling the gateway apart from other programs on the same port.

use std::net::{Ipv4Addr, SocketAddr, TcpStream};
use std::time::Duration;

use serde::Deserialize;

const TIMEOUT: Duration = Duration::from_secs(2);

/// What listens on a port of this computer.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Occupant {
    /// The port is free.
    Nothing,
    /// Something that isn't Hachi, or a Hachi that doesn't answer.
    AnotherProgram,
    /// A gateway. `hachi serve` also serves the web UI, and `hachi gateway` only with
    /// `--web-ui`.
    Hachi {
        /// Whether `/` is the web UI.
        serves_web_ui: bool,
    },
}

#[derive(Deserialize)]
struct Health {
    service: String,
}

/// Find out what holds `port`.
pub fn identify_occupant(port: u16) -> Occupant {
    let address = SocketAddr::from((Ipv4Addr::LOCALHOST, port));
    if TcpStream::connect_timeout(&address, TIMEOUT).is_err() {
        return Occupant::Nothing;
    }
    let agent = create_agent();
    let origin = format!("http://{address}");
    let is_hachi = agent
        .get(format!("{origin}/health"))
        .call()
        .and_then(|mut response| response.body_mut().read_json::<Health>())
        .is_ok_and(|health| health.service == "hachi-gateway");
    if !is_hachi {
        return Occupant::AnotherProgram;
    }
    let serves_web_ui = agent.get(&origin).call().is_ok_and(|response| {
        response
            .headers()
            .get("content-type")
            .and_then(|value| value.to_str().ok())
            .is_some_and(|value| value.starts_with("text/html"))
    });
    Occupant::Hachi { serves_web_ui }
}

/// Ask the gateway whether `token` lets you in.
pub fn accepts_token(port: u16, token: &str) -> bool {
    create_agent()
        .get(format!(
            "http://{}:{port}/capabilities",
            Ipv4Addr::LOCALHOST
        ))
        .header("Authorization", format!("Bearer {token}"))
        .call()
        .is_ok()
}

fn create_agent() -> ureq::Agent {
    // A proxy from the environment must not see the token.
    ureq::Agent::config_builder()
        .timeout_global(Some(TIMEOUT))
        .proxy(None)
        .build()
        .into()
}

/// Return the processes of this user that listen on `port`, or `None` if the system can't say.
///
/// A program of another user, or one that a tunnel leads to, could pretend to be Hachi. It must
/// not get the token, and isn't in this list.
#[cfg(target_os = "macos")]
pub(super) fn find_own_listeners(port: u16) -> Option<Vec<u32>> {
    let user = rustix::process::getuid().as_raw().to_string();
    let output = std::process::Command::new("/usr/sbin/lsof")
        .args(["-nP", "-a", "-u", &user, "-sTCP:LISTEN", "-t"])
        .arg(format!("-iTCP:{port}"))
        .output()
        .inspect_err(|error| log::error!("Could not ask who listens on the port: {error}"))
        .ok()?;
    let listing = String::from_utf8_lossy(&output.stdout);
    Some(
        listing
            .lines()
            .filter_map(|line| line.trim().parse().ok())
            .collect(),
    )
}

#[cfg(not(target_os = "macos"))]
pub(super) fn find_own_listeners(_port: u16) -> Option<Vec<u32>> {
    None
}
