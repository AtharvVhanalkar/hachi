//! The token that the gateway requires.

use std::fs;
use std::io;
use std::path::{Path, PathBuf};

use super::Environment;

/// Read the token from the places where the gateway looks for it, in its order.
///
/// The gateway writes the file on its first start. The app never makes a token up, because
/// past conversations belong to the token they were started with.
pub fn read_token(environment: &Environment, home: &Path) -> io::Result<String> {
    let setting = |name: &str| {
        let value = environment.get(name)?.trim();
        (!value.is_empty()).then(|| value.to_owned())
    };
    if let Some(token) = setting("HACHI_GATEWAY_API_TOKEN") {
        return Ok(token);
    }
    let file = setting("HACHI_GATEWAY_API_TOKEN_FILE")
        .map_or_else(|| home.join(".hachi").join("gateway-token"), PathBuf::from);
    Ok(fs::read_to_string(file)?.trim().to_owned())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_token_comes_from_the_same_places_as_in_the_gateway() {
        let home = tempfile::tempdir().unwrap();
        let named = home.path().join("named");
        fs::create_dir(home.path().join(".hachi")).unwrap();
        fs::write(home.path().join(".hachi/gateway-token"), "saved\n").unwrap();
        fs::write(&named, "from a file\n").unwrap();
        let mut environment = Environment::new();

        assert_eq!(read_token(&environment, home.path()).unwrap(), "saved");
        environment.insert(
            "HACHI_GATEWAY_API_TOKEN_FILE".into(),
            named.display().to_string(),
        );
        assert_eq!(
            read_token(&environment, home.path()).unwrap(),
            "from a file"
        );
        environment.insert("HACHI_GATEWAY_API_TOKEN".into(), " direct ".into());
        assert_eq!(read_token(&environment, home.path()).unwrap(), "direct");
    }
}
