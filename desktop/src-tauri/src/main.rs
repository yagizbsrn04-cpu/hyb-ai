#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]
//! Desktop client. It holds no copy of the interface or the backend: after a first setup it opens the web interface
//! of the chosen HYB AI server in its own window, so desktop and browser always behave the same.

use serde::{Deserialize, Serialize};
use std::{fs, path::PathBuf, time::Duration};
use tauri::{
    menu::{Menu, MenuItem, Submenu},
    AppHandle, Manager, WebviewUrl, WebviewWindowBuilder,
};
use tauri_plugin_opener::OpenerExt;
use url::Url;

#[derive(Serialize, Deserialize, Default)]
struct Config {
    server: Option<String>,
}

#[derive(Deserialize)]
struct Status {
    app: String,
    version: String,
}

fn config_path(app: &AppHandle) -> Result<PathBuf, String> {
    app.path().app_config_dir().map(|d| d.join("config.json")).map_err(|e| e.to_string())
}

fn load(app: &AppHandle) -> Config {
    config_path(app).ok().and_then(|p| fs::read_to_string(p).ok()).and_then(|s| serde_json::from_str(&s).ok()).unwrap_or_default()
}

fn save(app: &AppHandle, config: &Config) -> Result<(), String> {
    let path = config_path(app)?;
    if let Some(dir) = path.parent() {
        fs::create_dir_all(dir).map_err(|e| e.to_string())?;
    }
    fs::write(path, serde_json::to_string_pretty(config).map_err(|e| e.to_string())?).map_err(|e| e.to_string())
}

/// Accepts "server:8000" as well as a full address. Plain http is allowed only for this computer and private networks,
/// because a password sent to a public address without https can be read on the way.
fn parse_server(input: &str) -> Result<Url, String> {
    let text = input.trim();
    if text.is_empty() {
        return Err("empty".into());
    }
    let full = if text.contains("://") { text.to_string() } else { format!("http://{text}") };
    let url = Url::parse(&full).map_err(|_| "invalid".to_string())?;
    if !matches!(url.scheme(), "http" | "https") || url.host().is_none() || !url.username().is_empty() || url.password().is_some() {
        return Err("invalid".into());
    }
    if url.scheme() == "http" && !is_local(&url) {
        return Err("insecure".into());
    }
    Url::parse(&url.origin().ascii_serialization()).map_err(|_| "invalid".into())
}

fn is_local(url: &Url) -> bool {
    match url.host() {
        Some(url::Host::Domain(d)) => d == "localhost" || d.ends_with(".localhost") || d.ends_with(".local") || !d.contains('.'),
        Some(url::Host::Ipv4(ip)) => ip.is_loopback() || ip.is_private() || ip.is_link_local(),
        Some(url::Host::Ipv6(ip)) => ip.is_loopback() || (ip.segments()[0] & 0xfe00) == 0xfc00,
        None => false,
    }
}

async fn check(url: &Url) -> Result<String, String> {
    let client = reqwest::Client::builder().timeout(Duration::from_secs(8)).redirect(reqwest::redirect::Policy::none()).build().map_err(|e| e.to_string())?;
    let r = client.get(url.join("/api/v1/status").map_err(|_| "invalid".to_string())?).send().await.map_err(|_| "unreachable".to_string())?;
    if !r.status().is_success() {
        return Err("not_hyb".into());
    }
    let s: Status = r.json().await.map_err(|_| "not_hyb".to_string())?;
    if s.app == "hyb-ai" { Ok(s.version) } else { Err("not_hyb".into()) }
}

#[tauri::command]
fn get_server(app: AppHandle) -> Option<String> {
    load(&app).server
}

#[tauri::command]
async fn test_server(address: String) -> Result<String, String> {
    check(&parse_server(&address)?).await
}

#[tauri::command]
async fn connect(app: AppHandle, address: String) -> Result<(), String> {
    let url = parse_server(&address)?;
    check(&url).await?;
    save(&app, &Config { server: Some(url.to_string()) })?;
    open_server(&app, url)
}

#[tauri::command]
fn forget_server(app: AppHandle) -> Result<(), String> {
    save(&app, &Config::default())
}

fn open_setup(app: &AppHandle) -> Result<(), String> {
    if let Some(w) = app.get_webview_window("setup") {
        return w.set_focus().map_err(|e| e.to_string());
    }
    WebviewWindowBuilder::new(app, "setup", WebviewUrl::App("index.html".into()))
        .title("HYB AI")
        .inner_size(560.0, 640.0)
        .build()
        .map(|_| ())
        .map_err(|e| e.to_string())
}

fn open_server(app: &AppHandle, url: Url) -> Result<(), String> {
    if let Some(w) = app.get_webview_window("main") {
        w.destroy().map_err(|e| e.to_string())?;
    }
    let home = url.origin();
    let opener = app.clone();
    WebviewWindowBuilder::new(app, "main", WebviewUrl::External(url))
        .title("HYB AI")
        .inner_size(1280.0, 860.0)
        .min_inner_size(380.0, 500.0)
        // The window stays on the chosen server. Links to other sites open in the browser.
        .on_navigation(move |to| {
            if to.origin() == home || to.scheme() == "blob" || to.as_str() == "about:blank" {
                return true;
            }
            if matches!(to.scheme(), "http" | "https") {
                let _ = opener.opener().open_url(to.as_str(), None::<&str>);
            }
            false
        })
        .build()
        .map_err(|e| e.to_string())?;
    if let Some(w) = app.get_webview_window("setup") {
        let _ = w.close();
    }
    Ok(())
}

fn main() {
    tauri::Builder::default()
        .plugin(tauri_plugin_opener::init())
        .invoke_handler(tauri::generate_handler![get_server, test_server, connect, forget_server])
        .setup(|app| {
            let handle = app.handle().clone();
            let change = MenuItem::with_id(app, "change-server", "Change server / Sunucuyu değiştir", true, None::<&str>)?;
            let menu = Menu::default(&handle)?;
            menu.append(&Submenu::with_items(app, "HYB AI", true, &[&change])?)?;
            app.set_menu(menu)?;
            app.on_menu_event(|app, event| {
                if event.id() == "change-server" {
                    let _ = open_setup(app);
                }
            });
            match load(&handle).server.as_deref().map(parse_server) {
                Some(Ok(url)) => {
                    // The setup window opens instead when the server cannot be reached.
                    tauri::async_runtime::spawn(async move {
                        let ok = check(&url).await.is_ok();
                        let app = handle.clone();
                        let _ = handle.run_on_main_thread(move || {
                            let _ = if ok { open_server(&app, url) } else { open_setup(&app) };
                        });
                    });
                }
                _ => open_setup(&handle)?,
            }
            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("HYB AI could not start")
        .run(|_, _| {});
}

#[cfg(test)]
mod tests {
    use super::*;
    use tokio::io::{AsyncReadExt, AsyncWriteExt};

    #[test]
    fn addresses() {
        assert_eq!(parse_server("localhost:8000").unwrap().as_str(), "http://localhost:8000/");
        assert_eq!(parse_server(" https://hyb.example.com/chat?x=1 ").unwrap().as_str(), "https://hyb.example.com/");
        assert_eq!(parse_server("192.168.1.5:8000").unwrap().as_str(), "http://192.168.1.5:8000/");
        assert_eq!(parse_server("http://hyb.example.com").unwrap_err(), "insecure");
        assert_eq!(parse_server("http://8.8.8.8").unwrap_err(), "insecure");
        for bad in ["file:///etc/passwd", "javascript:alert(1)", "https://user:pw@example.com", "http://"] {
            assert!(parse_server(bad).is_err(), "{bad}");
        }
        assert_eq!(parse_server("  ").unwrap_err(), "empty");
    }

    async fn serve(body: &'static str) -> Url {
        let l = tokio::net::TcpListener::bind("127.0.0.1:0").await.unwrap();
        let port = l.local_addr().unwrap().port();
        tokio::spawn(async move {
            let (mut s, _) = l.accept().await.unwrap();
            let _ = s.read(&mut [0; 2048]).await;
            let _ = s.write_all(format!("HTTP/1.1 200 OK\r\ncontent-type: application/json\r\ncontent-length: {}\r\n\r\n{body}", body.len()).as_bytes()).await;
        });
        Url::parse(&format!("http://127.0.0.1:{port}")).unwrap()
    }

    #[tokio::test]
    async fn recognises_a_server() {
        assert_eq!(check(&serve(r#"{"app":"hyb-ai","version":"0.1.0"}"#).await).await.unwrap(), "0.1.0");
        assert_eq!(check(&serve(r#"{"hello":"world"}"#).await).await.unwrap_err(), "not_hyb");
        assert_eq!(check(&Url::parse("http://127.0.0.1:1").unwrap()).await.unwrap_err(), "unreachable");
    }
}
