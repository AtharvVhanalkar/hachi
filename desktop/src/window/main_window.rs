//! The one main window: first the app's own pages, then the web UI.

use std::sync::{Mutex, PoisonError};

use tauri::window::Color;
use tauri::{AppHandle, Manager, Theme, Url, Webview, WebviewUrl, WebviewWindowBuilder};
use tauri_plugin_opener::OpenerExt;

use super::destination::{Destination, choose_destination};
use super::popups::Popups;

/// The label of the main window. The permissions of the web UI name it.
pub const LABEL: &str = "main";

const SIZE: (f64, f64) = (1280.0, 820.0);
const MIN_SIZE: (f64, f64) = (480.0, 560.0);
/// The canvas color of each theme, so the window doesn't flash before its page is drawn.
const CANVAS_LIGHT: Color = Color(0xfb, 0xf7, 0xef, 0xff);
const CANVAS_DARK: Color = Color(0x16, 0x15, 0x1a, 0xff);
const STARTING_PAGE: &str = include_str!("../../pages/starting.html");
const STYLE: &str = include_str!("../../pages/style.css");
const MARK: &str = include_str!("../../pages/mark.svg");
/// Where the start page is written. The web UI then loads in the process that WebKit started for
/// it, while a page with an address of its own would keep that process and need a second one.
const BLANK: &str = "about:blank";
/// The scheme of the "Try again" link on the problem page.
const OWN_SCHEME: &str = "hachi-desktop";

/// What the window shows.
#[derive(Clone)]
enum Content {
    Starting,
    Problem {
        reason: String,
        output: String,
    },
    /// The web UI, with the token in the fragment, which the page takes out right away.
    WebUi(Url),
}

/// Opens the main window, and remembers what it shows while it is closed.
pub struct MainWindow {
    gateway: Url,
    content: Mutex<Content>,
    popups: Popups,
    scripts: String,
    retry: Box<dyn Fn(&AppHandle) + Send + Sync>,
}

impl MainWindow {
    /// Create the window's state, without opening it yet.
    ///
    /// `gateway` is the address whose pages may load, `scripts` runs before each of them, and
    /// `retry` is called when you ask for another try on the problem page.
    pub fn new(
        gateway: Url,
        scripts: String,
        retry: impl Fn(&AppHandle) + Send + Sync + 'static,
    ) -> Self {
        Self {
            popups: Popups::new(gateway.clone()),
            gateway,
            content: Mutex::new(Content::Starting),
            scripts,
            retry: Box::new(retry),
        }
    }

    /// Bring the window to the front, and open it again if it was closed.
    pub fn show(&self, app: &AppHandle) -> tauri::Result<()> {
        let Some(window) = app.get_webview_window(LABEL) else {
            return self.open(app);
        };
        window.unminimize()?;
        window.show()?;
        window.set_focus()
    }

    /// Say that Hachi is starting.
    pub fn show_starting(&self, app: &AppHandle) -> tauri::Result<()> {
        self.change(app, Content::Starting)
    }

    /// Say why Hachi can't start.
    pub fn show_problem(
        &self,
        app: &AppHandle,
        reason: String,
        output: String,
    ) -> tauri::Result<()> {
        self.change(app, Content::Problem { reason, output })
    }

    /// Load the web UI, signed in with `token`.
    pub fn show_web_ui(&self, app: &AppHandle, token: String) -> tauri::Result<()> {
        let mut address = self.gateway.clone();
        address.set_fragment(Some(&encode(&[("token", &token)])?));
        self.popups.sign_in_with(token);
        self.change(app, Content::WebUi(address))
    }

    /// Go to a page of the web UI without loading it again, so that a draft survives.
    pub fn open_page(&self, app: &AppHandle, path: &str) -> tauri::Result<()> {
        self.show(app)?;
        let Some(window) = app.get_webview_window(LABEL) else {
            return Ok(());
        };
        let path = serde_json::Value::from(path);
        window.eval(format!(
            "history.pushState({{}}, '', {path}); dispatchEvent(new PopStateEvent('popstate'));"
        ))
    }

    /// Load what the window shows once more, after its page has crashed.
    pub fn load_again(&self, webview: &Webview) -> tauri::Result<()> {
        webview.navigate(self.address()?)
    }

    fn change(&self, app: &AppHandle, content: Content) -> tauri::Result<()> {
        *self.content.lock().unwrap_or_else(PoisonError::into_inner) = content;
        match app.get_webview_window(LABEL) {
            Some(window) => window.navigate(self.address()?),
            // The window shows it when you open it again.
            None => Ok(()),
        }
    }

    fn open(&self, app: &AppHandle) -> tauri::Result<()> {
        let builder = WebviewWindowBuilder::new(app, LABEL, WebviewUrl::External(self.address()?))
            .title("Hachi")
            .inner_size(SIZE.0, SIZE.1)
            .min_inner_size(MIN_SIZE.0, MIN_SIZE.1)
            .initialization_script(starting_script())
            .initialization_script(&self.scripts)
            // The page takes dropped files itself, as in a browser.
            .disable_drag_drop_handler();
        let handler = app.clone();
        let popups = self.popups.clone();
        let builder =
            builder.on_new_window(move |url, features| popups.open(&handler, url, features));
        let handler = app.clone();
        let window = builder
            .on_navigation(move |url| {
                handler
                    .state::<MainWindow>()
                    .inner()
                    .may_load(&handler, url)
            })
            .build()?;
        let canvas = if window.theme()? == Theme::Dark {
            CANVAS_DARK
        } else {
            CANVAS_LIGHT
        };
        window.set_background_color(Some(canvas))
    }

    fn content(&self) -> Content {
        self.content
            .lock()
            .unwrap_or_else(PoisonError::into_inner)
            .clone()
    }

    /// Return whether an address may load in the window, and open it elsewhere if not.
    fn may_load(&self, app: &AppHandle, url: &Url) -> bool {
        if url.scheme() == OWN_SCHEME {
            (self.retry)(app);
            return false;
        }
        // The app's own pages, and the frames of a page such as a preview.
        let is_local = url.scheme() == "tauri" || url.host_str() == Some("tauri.localhost");
        if is_local || url.as_str() == BLANK {
            return true;
        }
        match choose_destination(url, &self.gateway) {
            Destination::App | Destination::Preview => true,
            Destination::System => {
                open_in_system(app, url);
                false
            }
            Destination::Refused => false,
        }
    }

    fn address(&self) -> tauri::Result<Url> {
        // The address of the app's own pages differs between systems.
        let own = if cfg!(windows) {
            "http://tauri.localhost/"
        } else {
            "tauri://localhost/"
        };
        let own = Url::parse(own).map_err(tauri::Error::InvalidUrl)?;
        Ok(match self.content() {
            Content::Starting => Url::parse(BLANK).map_err(tauri::Error::InvalidUrl)?,
            Content::Problem { reason, output } => {
                let mut page = own.join("problem.html").map_err(tauri::Error::InvalidUrl)?;
                page.set_fragment(Some(&encode(&[("reason", &reason), ("output", &output)])?));
                page
            }
            Content::WebUi(address) => address,
        })
    }
}

/// Return the script that fills the blank page while Hachi starts.
fn starting_script() -> String {
    let page = STARTING_PAGE.replace("<!-- mark.svg -->", MARK);
    let page = serde_json::Value::from(format!("<title>Hachi</title><style>{STYLE}</style>{page}"));
    format!(
        "if (location.href === '{BLANK}') addEventListener('DOMContentLoaded', () => {{ \
         document.documentElement.lang = 'en'; \
         document.documentElement.innerHTML = {page}; }});"
    )
}

/// Encode names and values as `URLSearchParams` reads them.
fn encode(fields: &[(&str, &str)]) -> tauri::Result<String> {
    let url = Url::parse_with_params("x:/", fields).map_err(tauri::Error::InvalidUrl)?;
    Ok(url.query().unwrap_or_default().to_owned())
}

/// Open an address in the browser, or in the program for email or calls.
pub(super) fn open_in_system(app: &AppHandle, url: &Url) {
    if let Err(error) = app.opener().open_url(url.as_str(), None::<&str>) {
        log::error!("Could not open an address outside the app: {error}");
    }
}
