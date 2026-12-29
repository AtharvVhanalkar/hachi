//! Telling the gateway apart from another program on the same port.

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
    /// A gateway. `hachi serve` also serves the web UI, and `hachi gateway` only the API.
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
    let agent: ureq::Agent = ureq::Agent::config_builder()
        .timeout_global(Some(TIMEOUT))
        .proxy(None)
        .build()
        .into();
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
