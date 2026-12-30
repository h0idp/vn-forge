#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub enum Lang {
    Es,
    En,
}

pub struct Strings {
    pub subtitle_prefix: &'static str,
    pub tab_install: &'static str,
    pub tab_guide: &'static str,

    pub src_label: &'static str,
    pub src_hint: &'static str,
    pub src_placeholder: &'static str,
    pub dst_label: &'static str,
    pub dst_hint: &'static str,
    pub dst_placeholder: &'static str,
    pub browse_btn: &'static str,

    pub detect_empty: &'static str,
    pub detect_ok: &'static str,
    pub detect_invalid: &'static str,

    pub lang_section: &'static str,
    pub lang_hint: &'static str,

    pub payload_missing: &'static str,
    pub pick_payload_btn: &'static str,

    pub install_btn: &'static str,
    pub installing_btn: &'static str,
    pub open_folder_btn: &'static str,
    pub show_log: &'static str,
    pub hide_log: &'static str,

    pub status_ready: &'static str,
    pub status_done_generic: &'static str,
    pub status_done_exe_prefix: &'static str,
    pub status_error_prefix: &'static str,
    pub err_missing_paths: &'static str,
    pub err_same_dir: &'static str,

    pub guide_intro_title: &'static str,
    pub guide_intro_body: &'static str,
    pub guide_req_title: &'static str,
    pub guide_req_body: &'static str,
    pub guide_includes_title: &'static str,
    pub guide_inc_verify: &'static str,
    pub guide_inc_shim: &'static str,
    pub guide_inc_clean_copy: &'static str,
    pub guide_cli_title: &'static str,
}

pub fn strings(lang: Lang) -> &'static Strings {
    match lang {
        Lang::Es => &ES,
        Lang::En => &EN,
    }
}

static ES: Strings = Strings {
    subtitle_prefix: "Parche de Localización",
    tab_install: "Instalar",
    tab_guide: "Guía",

    src_label: "ARCHIVOS ORIGINALES",
    src_hint: "Selecciona la carpeta con los archivos originales del juego (tu copia original nunca se modifica).",
    src_placeholder: "Carpeta con los archivos originales del juego...",
    dst_label: "CARPETA DE DESTINO",
    dst_hint: "Se creará una copia limpia y lista para jugar. Tus archivos originales nunca se modifican.",
    dst_placeholder: "Carpeta donde instalar la versión parcheada...",
    browse_btn: "Elegir...",

    detect_empty: "Selecciona la carpeta con tus archivos originales del juego.",
    detect_ok: "Archivos originales detectados y listos para verificar (SHA-256).",
    detect_invalid: "No se encontraron los archivos originales esperados en esta carpeta.",

    lang_section: "IDIOMA A INSTALAR",
    lang_hint: "Elige el idioma de localización incluido en este parche.",

    payload_missing: "No se encontró un paquete de parche incrustado ni una carpeta payload/.",
    pick_payload_btn: "Elegir payload...",

    install_btn: "Instalar parche",
    installing_btn: "Instalando...",
    open_folder_btn: "Abrir carpeta",
    show_log: "Mostrar detalles",
    hide_log: "Ocultar detalles",

    status_ready: "Listo para instalar.",
    status_done_generic: "Instalación completada y verificada (SHA-256 OK).",
    status_done_exe_prefix: "Instalación completada. Ejecuta",
    status_error_prefix: "Error:",
    err_missing_paths: "Elige primero la carpeta de origen y la carpeta de destino.",
    err_same_dir: "La carpeta de destino debe ser distinta a la de origen para no tocar tus archivos originales.",

    guide_intro_title: "¿Qué hace este parcheador?",
    guide_intro_body: "Es una aplicación nativa y autocontenida escrita en Rust (sin Python ni dependencias externas) que toma tu copia original del juego y crea una instalación limpia, parcheada y lista para Windows 10/11.",
    guide_req_title: "¿Qué necesitas?",
    guide_req_body: "Únicamente una carpeta con los archivos originales del juego. El parcheador nunca sobrescribe ni modifica tus archivos originales.",
    guide_includes_title: "Qué incluye este paquete",
    guide_inc_verify: "Verificación criptográfica SHA-256 antes y después de aplicar cada archivo.",
    guide_inc_shim: "Compatibilidad nativa con Windows 10/11 sin necesidad de Locale Emulator (shim proxy incluido).",
    guide_inc_clean_copy: "Instalación limpia en una carpeta separada preservando tu copia original intacta.",
    guide_cli_title: "Línea de comandos (opcional)",
};

static EN: Strings = Strings {
    subtitle_prefix: "Localization Patch",
    tab_install: "Install",
    tab_guide: "Guide",

    src_label: "ORIGINAL GAME FILES",
    src_hint: "Select the folder containing your original game files (your original copy is never modified).",
    src_placeholder: "Folder with the original game files...",
    dst_label: "DESTINATION FOLDER",
    dst_hint: "A clean, ready-to-play copy will be created. Your original files are never modified.",
    dst_placeholder: "Folder where the patched version will be installed...",
    browse_btn: "Browse...",

    detect_empty: "Select the folder containing your original game files.",
    detect_ok: "Original game files detected and ready for SHA-256 verification.",
    detect_invalid: "Expected original game files were not found in this folder.",

    lang_section: "LANGUAGE TO INSTALL",
    lang_hint: "Choose which localization included in this patch you want to install.",

    payload_missing: "No embedded patch payload or external payload/ folder was found.",
    pick_payload_btn: "Select payload...",

    install_btn: "Install Patch",
    installing_btn: "Installing...",
    open_folder_btn: "Open Folder",
    show_log: "Show details",
    hide_log: "Hide details",

    status_ready: "Ready to install.",
    status_done_generic: "Installation completed and verified (SHA-256 OK).",
    status_done_exe_prefix: "Installation complete. Run",
    status_error_prefix: "Error:",
    err_missing_paths: "Choose both the original folder and destination folder first.",
    err_same_dir: "Destination must be a separate folder from the original game directory.",

    guide_intro_title: "What does this patcher do?",
    guide_intro_body: "It is a native, self-contained Rust application (no Python or external dependencies) that reads your untouched original game copy and creates a clean patched installation ready for Windows 10/11.",
    guide_req_title: "What do you need?",
    guide_req_body: "Only a folder containing your original game files. The patcher never modifies or overwrites your originals.",
    guide_includes_title: "What's included in this package",
    guide_inc_verify: "Cryptographic SHA-256 verification before and after patching every file.",
    guide_inc_shim: "Native Windows 10/11 compatibility with zero Locale Emulator required (proxy shim bundled).",
    guide_inc_clean_copy: "Clean installation into a separate folder leaving your original copy untouched.",
    guide_cli_title: "Command line (optional)",
};
