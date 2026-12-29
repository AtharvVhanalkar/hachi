//! The windows that a page opens: sign-ins and previews.

use serde_json::json;

use crate::world::{TOKEN, World, wait_until};

/// How the web UI opens the sign-in to an account.
const SIGN_IN: &str = "
    const popup = window.open(
        'OUTSIDE/sign-in', 'hachi_oauth_google',
        'width=600,height=700,left=10,top=10,toolbar=no,menubar=no',
    );
    await report('opened', { isWindow: popup !== null, closed: popup?.closed });
";

fn accounts(google: bool) -> String {
    json!([{ "id": "slack", "connected": true }, { "id": "google", "connected": google }])
        .to_string()
}

#[test]
fn a_sign_in_waits_in_a_popup_until_the_account_is_connected() {
    let script = "
        await until(() => isSet('look-again'));
        await report('still-open', !popup.closed);
        await until(() => popup.closed);
        await report('closed');
    ";
    let world = World::new(&format!("{SIGN_IN}{script}"));
    world.write("gateway/integrations", &accounts(false));
    let mut app = world.start();

    assert_eq!(
        app.report("opened"),
        json!({ "isWindow": true, "closed": false })
    );
    // An account that was connected before doesn't end the wait.
    app.wait_until("the app asks for the accounts twice", |world| {
        world.requests("/integrations") >= 2
    });
    world.raise("look-again");
    assert_eq!(app.report("still-open"), true);
    world.write("gateway/integrations", &accounts(true));
    app.report("closed");

    let provider = format!("{}/sign-in", world.outside.address());
    assert_eq!(world.opened(), [provider]);
    assert_eq!(world.outside.requests(), [""; 0]);
    assert_eq!(world.page_loads(), 1);
    app.quit();
}

#[test]
fn a_page_can_close_its_sign_in_popup() {
    let script = "
        popup.close();
        await until(() => popup.closed);
        await report('closed');
    ";
    let world = World::new(&format!("{SIGN_IN}{script}"));
    let mut app = world.start();

    app.report("closed");
    app.quit();
}

#[test]
fn a_file_opens_in_a_window_that_leads_nowhere_else() {
    // A script in the file can only do this, because it comes from the page itself.
    let script = "
        const file = `<script>(async () => {
            const send = (value) => fetch(location.origin + '/report', {
                method: 'POST', body: JSON.stringify({ name: 'preview', value }),
            });
            const invoke = window.__TAURI_INTERNALS__?.invoke;
            const command = invoke
                ? await invoke('notification_permission').then(() => 'allowed', () => 'refused')
                : 'refused';
            location.href = 'OUTSIDE/from-preview';
            location.href = location.origin + '/from-preview';
            const tab = window.open('OUTSIDE/tab-from-preview');
            await send({ command, tab, scheme: location.protocol });
        })()</` + `script>`;
        // The web UI opens it after a request, when the click is over.
        await until(() => isSet('open'));
        const url = URL.createObjectURL(new Blob([file], { type: 'text/html' }));
        window.open(url, '_blank', 'noopener,noreferrer');
        await report('opened');
    ";
    let world = World::new(script);
    let mut app = world.start();
    world.raise("open");

    assert_eq!(
        app.report("preview"),
        json!({ "command": "refused", "tab": null, "scheme": "blob:" })
    );
    app.quit();
    assert_eq!(world.requests("/from-preview"), 0);
    assert_eq!(world.outside.requests(), [""; 0]);
    assert_eq!(world.page_loads(), 1);
}

#[test]
fn the_gateway_is_asked_about_accounts_with_the_token() {
    let world = World::new(SIGN_IN);
    world.write("gateway/integrations", &accounts(false));
    let mut app = world.start();
    app.report("opened");
    app.wait_until("the app has read the accounts", |world| {
        world.read("gateway/read-integrations") == TOKEN
    });
    app.quit();
}

#[test]
fn a_file_that_the_window_cannot_show_is_saved() {
    // The web UI opens every attached file like this, whatever its type is.
    let script = "
        const type = 'application/vnd.openxmlformats-officedocument.wordprocessingml.document';
        const file = new Blob(['the text of the document'], { type });
        window.open(URL.createObjectURL(file), '_blank', 'noopener,noreferrer');
        await report('opened');
    ";
    let world = World::new(script);
    let downloads = world.path("home/Downloads");
    std::fs::create_dir(&downloads).unwrap();
    let mut app = world.start();
    app.report("opened");

    app.wait_until("the file is in the downloads folder", |_| {
        let files = std::fs::read_dir(&downloads).unwrap().flatten();
        let mut texts = files.filter_map(|file| std::fs::read_to_string(file.path()).ok());
        texts.any(|text| text == "the text of the document")
    });
    // No empty window stays behind.
    wait_until("only the main window is left", || app.main_windows() == "1");
    app.quit();
}
