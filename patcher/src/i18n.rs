#[derive(Clone, Copy, PartialEq, Eq)]
pub enum Lang {
    Es,
    En,
}

pub struct Strings {
    pub app_subtitle: &'static str,
    pub payload_loaded: &'static str,
    pub payload_missing: &'static str,
    pub source_label: &'static str,
    pub dest_label: &'static str,
    pub browse: &'static str,
    pub pick_payload: &'static str,
    pub install_btn: &'static str,
    pub installing: &'static str,
    pub open_dest: &'static str,
    pub source_ok: &'static str,
    pub source_mismatch: &'static str,
    pub dest_same_as_source: &'static str,
    pub ready_hint: &'static str,
    pub log_title: &'static str,
    pub done_ok: &'static str,
}

pub fn strings(lang: Lang) -> Strings {
    match lang {
        Lang::Es => Strings {
            app_subtitle: "Parcheador independiente — tus archivos originales nunca se modifican",
            payload_loaded: "Paquete cargado",
            payload_missing: "No se encontró payload/patch_manifest.json junto al .exe",
            source_label: "Carpeta del juego original (solo lectura)",
            dest_label: "Carpeta de destino (nueva copia parcheada)",
            browse: "Elegir...",
            pick_payload: "Elegir carpeta payload...",
            install_btn: "Instalar parche",
            installing: "Instalando...",
            open_dest: "Abrir destino",
            source_ok: "Archivos originales verificados",
            source_mismatch: "La carpeta no contiene los archivos originales esperados",
            dest_same_as_source: "El destino debe ser una carpeta distinta a la original",
            ready_hint: "Selecciona la carpeta del juego original y una carpeta de destino.",
            log_title: "Registro de instalación",
            done_ok: "Parche instalado y verificado correctamente (SHA-256 OK).",
        },
        Lang::En => Strings {
            app_subtitle: "Standalone patcher — your original game files are never modified",
            payload_loaded: "Payload loaded",
            payload_missing: "Could not find payload/patch_manifest.json next to the .exe",
            source_label: "Original game folder (read-only)",
            dest_label: "Destination folder (new patched copy)",
            browse: "Browse...",
            pick_payload: "Select payload folder...",
            install_btn: "Install Patch",
            installing: "Installing...",
            open_dest: "Open Destination",
            source_ok: "Original files verified",
            source_mismatch: "Folder is missing expected original game files",
            dest_same_as_source: "Destination must be a different folder from the original",
            ready_hint: "Select the original game folder and a clean destination folder.",
            log_title: "Installation log",
            done_ok: "Patch installed and verified successfully (SHA-256 OK).",
        },
    }
}
