//! App Nebula: la ventana para configurar el Pad.
//! Las imágenes las dibuja nebula_vista.py, con el mismo código que usa el panel.
use serde_json::{json, Value};
use std::io::{BufRead, BufReader, Write};
use std::path::PathBuf;
use std::process::{Child, ChildStdin, ChildStdout, Command, Stdio};
use std::sync::{Arc, Mutex};
use tauri::Manager;

const SERVICIO: &str = "nebula-panel";

struct Proceso {
    hijo: Child,
    entrada: ChildStdin,
    salida: BufReader<ChildStdout>,
}

impl Drop for Proceso {
    fn drop(&mut self) {
        let _ = self.hijo.kill();
        let _ = self.hijo.wait();
    }
}

/// El ayudante de Python: se abre con el primer pedido y se vuelve a abrir si se cae.
struct Ayudante {
    carpeta: PathBuf,
    proceso: Mutex<Option<Proceso>>,
}

impl Ayudante {
    fn abrir(&self) -> Result<Proceso, String> {
        let mut hijo = Command::new("/usr/bin/python3")
            .arg("-u")
            .arg(self.carpeta.join("nebula_vista.py"))
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .spawn()
            .map_err(|e| format!("No pude abrir Python: {e}"))?;
        let entrada = hijo.stdin.take().ok_or("sin entrada")?;
        let salida = BufReader::new(hijo.stdout.take().ok_or("sin salida")?);
        Ok(Proceso { hijo, entrada, salida })
    }

    fn intentar(p: &mut Proceso, pedido: &str) -> Option<Value> {
        writeln!(p.entrada, "{pedido}").ok()?;
        p.entrada.flush().ok()?;
        let mut r = String::new();
        match p.salida.read_line(&mut r) {
            Ok(n) if n > 0 => serde_json::from_str(&r).ok(),
            _ => None,
        }
    }

    fn pedir(&self, pedido: &Value) -> Result<Value, String> {
        let texto = pedido.to_string(); // siempre un solo renglón
        let mut lugar = self.proceso.lock().unwrap_or_else(|e| e.into_inner());
        for _ in 0..2 {
            if lugar.is_none() {
                *lugar = Some(self.abrir()?);
            }
            if let Some(mut r) = lugar.as_mut().and_then(|p| Self::intentar(p, &texto)) {
                return match r.get("error").and_then(Value::as_str) {
                    Some(e) => Err(e.to_string()),
                    None => Ok(r["bien"].take()),
                };
            }
            *lugar = None;
        }
        Err(format!("No responde {}", self.carpeta.join("nebula_vista.py").display()))
    }
}

type Compartido = Arc<Ayudante>;

async fn aparte<T: Send + 'static>(f: impl FnOnce() -> Result<T, String> + Send + 'static) -> Result<T, String> {
    tauri::async_runtime::spawn_blocking(f).await.map_err(|e| e.to_string())?
}

#[tauri::command]
async fn pedir(que: String, datos: Value, ayudante: tauri::State<'_, Compartido>) -> Result<Value, String> {
    let a = ayudante.inner().clone();
    let mut p = datos;
    if !p.is_object() {
        p = json!({});
    }
    p["que"] = Value::String(que);
    aparte(move || a.pedir(&p)).await
}

fn activo() -> bool {
    Command::new("systemctl")
        .args(["--user", "is-active", "--quiet", SERVICIO])
        .status()
        .is_ok_and(|s| s.success())
}

/// ¿El panel está andando y tiene abierto el túnel con el Pad?
#[tauri::command]
async fn estado() -> Result<Value, String> {
    aparte(|| {
        let servicio = activo();
        let conectado = servicio
            && Command::new("pgrep")
                .args(["-f", "^ssh .*-W 127.0.0.1:7777"])
                .stdout(Stdio::null())
                .status()
                .is_ok_and(|s| s.success());
        Ok(json!({ "servicio": servicio, "conectado": conectado }))
    })
    .await
}

#[tauri::command]
async fn encender() -> Result<(), String> {
    aparte(|| {
        let r = Command::new("systemctl").args(["--user", "restart", SERVICIO]).output().map_err(|e| e.to_string())?;
        if r.status.success() { Ok(()) } else { Err(String::from_utf8_lossy(&r.stderr).trim().to_string()) }
    })
    .await
}

/// La carpeta con los programas del panel: --carpeta RUTA, o la de al lado del código.
fn carpeta() -> PathBuf {
    let mut a = std::env::args_os().skip(1);
    while let Some(x) = a.next() {
        if x == "--carpeta" {
            if let Some(r) = a.next() {
                return PathBuf::from(r);
            }
        }
    }
    PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("..")
}

fn main() {
    tauri::Builder::default()
        .plugin(tauri_plugin_single_instance::init(|app, _, _| {
            if let Some(v) = app.get_webview_window("main") {
                let _ = v.unminimize();
                let _ = v.set_focus();
            }
        }))
        .manage(Arc::new(Ayudante { carpeta: carpeta(), proceso: Mutex::new(None) }) as Compartido)
        .invoke_handler(tauri::generate_handler![pedir, estado, encender])
        .run(tauri::generate_context!())
        .expect("no se pudo abrir la ventana");
}
