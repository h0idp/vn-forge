//! Plain INI configuration parser for `vn_forge_shim.ini` (zero external crates).

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct ShimConfig {
    /// Emulated ANSI code page (e.g. 932 = Shift-JIS, 1252 = Western Latin, 0 = disabled).
    pub codepage: u32,
    /// Emulated LCID (e.g. 1041 = 0x0411 ja-JP, 0 = disabled).
    pub lcid: u32,
    /// GDI font charset override (-1 = keep original, 0 = ANSI, 1 = DEFAULT, 128 = SHIFTJIS).
    pub charset: i32,
    /// Optional replacement font face name (UTF-8, converted to UTF-16 for CreateFont*W).
    pub face_name: String,
    /// Optional relative path to a private TTF/OTF font file loaded via AddFontResourceExW(FR_PRIVATE).
    pub private_font: String,
    /// Optional comma-separated extra game DLLs (e.g. `MainSystem.dll`) whose IAT should also be patched.
    pub hook_modules: Vec<String>,
    pub hook_multibyte: bool,
    pub hook_locale_queries: bool,
    pub hook_file_paths: bool,
    pub hook_window_text: bool,
    pub hook_menus: bool,
    pub hook_fonts: bool,
    pub hook_display: bool,
    pub logical_width: i32,
    pub logical_height: i32,
    /// Optional extra command-line arguments appended to GetCommandLineA/W
    /// (e.g. `-fsmethod=cds -dbstyle=gdi` to force KiriKiri2 GDI + CDS fullscreen).
    pub extra_args: String,
}

impl Default for ShimConfig {
    fn default() -> Self {
        Self {
            codepage: 932,
            lcid: 1041,
            charset: -1,
            face_name: String::new(),
            private_font: String::new(),
            hook_modules: Vec::new(),
            hook_multibyte: true,
            hook_locale_queries: true,
            hook_file_paths: true,
            hook_window_text: true,
            hook_menus: true,
            hook_fonts: true,
            hook_display: false,
            logical_width: 800,
            logical_height: 600,
            extra_args: String::new(),
        }
    }
}

fn parse_bool(val: &str, default: bool) -> bool {
    match val.trim().to_ascii_lowercase().as_str() {
        "1" | "true" | "yes" | "on" => true,
        "0" | "false" | "no" | "off" => false,
        _ => default,
    }
}

fn parse_u32_auto(val: &str, default: u32) -> u32 {
    let t = val.trim();
    if let Some(hex) = t.strip_prefix("0x").or_else(|| t.strip_prefix("0X")) {
        u32::from_str_radix(hex, 16).unwrap_or(default)
    } else {
        t.parse::<u32>().unwrap_or(default)
    }
}

impl ShimConfig {
    pub fn parse_ini(text: &str) -> Self {
        let mut cfg = Self::default();
        let mut section = String::new();

        for raw_line in text.lines() {
            let line = raw_line.trim();
            if line.is_empty() || line.starts_with('#') || line.starts_with(';') {
                continue;
            }
            if line.starts_with('[') && line.ends_with(']') {
                section = line[1..line.len() - 1].trim().to_ascii_lowercase();
                continue;
            }
            let Some((k, v)) = line.split_once('=') else {
                continue;
            };
            let key = k.trim().to_ascii_lowercase();
            let val = v.trim();

            match (section.as_str(), key.as_str()) {
                ("locale", "codepage") | ("", "codepage") => {
                    cfg.codepage = parse_u32_auto(val, cfg.codepage);
                }
                ("locale", "lcid") | ("", "lcid") => {
                    cfg.lcid = parse_u32_auto(val, cfg.lcid);
                }
                ("font", "charset") | ("", "charset") => {
                    cfg.charset = val.parse::<i32>().unwrap_or(cfg.charset);
                }
                ("font", "face_name") | ("", "face_name") => {
                    cfg.face_name = val.to_string();
                }
                ("font", "private_font") | ("", "private_font") => {
                    cfg.private_font = val.to_string();
                }
                ("compat", "hook_modules") | ("", "hook_modules") => {
                    cfg.hook_modules = val
                        .split(',')
                        .map(|s| s.trim().to_string())
                        .filter(|s| !s.is_empty())
                        .collect();
                }
                ("compat", "hook_multibyte") => {
                    cfg.hook_multibyte = parse_bool(val, cfg.hook_multibyte);
                }
                ("compat", "hook_locale_queries") => {
                    cfg.hook_locale_queries = parse_bool(val, cfg.hook_locale_queries);
                }
                ("compat", "hook_file_paths") => {
                    cfg.hook_file_paths = parse_bool(val, cfg.hook_file_paths);
                }
                ("compat", "hook_window_text") => {
                    cfg.hook_window_text = parse_bool(val, cfg.hook_window_text);
                }
                ("compat", "hook_menus") => {
                    cfg.hook_menus = parse_bool(val, cfg.hook_menus);
                }
                ("compat", "hook_fonts") => {
                    cfg.hook_fonts = parse_bool(val, cfg.hook_fonts);
                }
                ("display", "hook_display") | ("compat", "hook_display") => {
                    cfg.hook_display = parse_bool(val, cfg.hook_display);
                }
                ("display", "logical_width") => {
                    cfg.logical_width = val.parse::<i32>().unwrap_or(cfg.logical_width);
                }
                ("display", "logical_height") => {
                    cfg.logical_height = val.parse::<i32>().unwrap_or(cfg.logical_height);
                }
                ("compat", "extra_args") | ("display", "extra_args") | ("", "extra_args") => {
                    cfg.extra_args = val.to_string();
                }
                _ => {}
            }
        }
        cfg
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn parses_ini_with_hex_and_font_overrides() {
        let ini = r#"
# vn-forge locale shim config
[locale]
codepage = 932
lcid = 0x0411

[font]
charset = 0
face_name = Noto Sans
private_font = fonts\NotoSans-Regular.ttf

[compat]
hook_multibyte = true
hook_locale_queries = true
hook_file_paths = false
hook_window_text = true
hook_menus = true
hook_fonts = true

[display]
hook_display = true
logical_width = 1024
logical_height = 768
extra_args = -fsmethod=cds -dbstyle=gdi
"#;
        let cfg = ShimConfig::parse_ini(ini);
        assert_eq!(cfg.codepage, 932);
        assert_eq!(cfg.lcid, 0x0411);
        assert_eq!(cfg.charset, 0);
        assert_eq!(cfg.face_name, "Noto Sans");
        assert_eq!(cfg.private_font, r"fonts\NotoSans-Regular.ttf");
        assert!(cfg.hook_multibyte);
        assert!(cfg.hook_locale_queries);
        assert!(!cfg.hook_file_paths);
        assert!(cfg.hook_window_text);
        assert!(cfg.hook_menus);
        assert!(cfg.hook_fonts);
        assert!(cfg.hook_display);
        assert_eq!(cfg.logical_width, 1024);
        assert_eq!(cfg.logical_height, 768);
        assert_eq!(cfg.extra_args, "-fsmethod=cds -dbstyle=gdi");
    }

    #[test]
    fn defaults_cover_shift_jis_without_font_override() {
        let cfg = ShimConfig::default();
        assert_eq!(cfg.codepage, 932);
        assert_eq!(cfg.lcid, 1041);
        assert_eq!(cfg.charset, -1);
        assert!(cfg.face_name.is_empty());
        assert!(cfg.hook_menus);
        assert!(!cfg.hook_display);
        assert_eq!(cfg.logical_width, 800);
        assert_eq!(cfg.logical_height, 600);
        assert!(cfg.extra_args.is_empty());
    }
}
