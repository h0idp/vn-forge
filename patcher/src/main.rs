#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

mod engine;
mod i18n;

use eframe::egui::{
    self, Color32, ColorImage, CornerRadius, FontData, FontDefinitions, FontFamily, FontId, Margin,
    Pos2, Rect, RichText, Sense, Stroke, StrokeKind, TextureHandle, TextureOptions, Vec2,
};
use engine::{
    embedded_icon::EMBEDDED_ICON_RGBA, load_manifest_from_dir, quick_check_source,
    resolve_initial_payload, run_install, PatchManifest, PayloadSource, ProgressEvent,
};
use i18n::{strings, Lang};
use std::path::{Path, PathBuf};
use std::process::Command;
use std::sync::mpsc::{self, Receiver};
use std::thread;

// Calibrated dark palette (derived from LOST-M Patch)
const BG_CANVAS: Color32 = Color32::from_rgb(18, 18, 23);
const SURFACE_CARD: Color32 = Color32::from_rgb(27, 27, 34);
const SURFACE_WELL: Color32 = Color32::from_rgb(19, 19, 25);
const SURFACE_PILL: Color32 = Color32::from_rgb(44, 44, 56);
const SURFACE_PILL_HOVER: Color32 = Color32::from_rgb(54, 54, 68);
const BORDER_CARD: Color32 = Color32::from_rgb(42, 42, 53);
const BORDER_SUBTLE: Color32 = Color32::from_rgb(36, 36, 46);
const SPECULAR_TOP: Color32 = Color32::from_rgb(58, 58, 72);
const SPECULAR_PILL: Color32 = Color32::from_rgb(68, 68, 84);

const ACCENT: Color32 = Color32::from_rgb(228, 72, 134);
const ACCENT_HOVER: Color32 = Color32::from_rgb(240, 88, 148);
const ACCENT_PRESS: Color32 = Color32::from_rgb(196, 56, 112);
const ACCENT_DISABLED_BG: Color32 = Color32::from_rgb(56, 38, 48);
const ACCENT_DISABLED_FG: Color32 = Color32::from_rgb(138, 116, 128);

const LABEL_PRIMARY: Color32 = Color32::from_rgb(244, 244, 248);
const LABEL_SECONDARY: Color32 = Color32::from_rgb(154, 154, 170);
const LABEL_TERTIARY: Color32 = Color32::from_rgb(112, 112, 128);

const STATUS_OK: Color32 = Color32::from_rgb(52, 211, 153);
const STATUS_ERR: Color32 = Color32::from_rgb(248, 113, 133);

const COMPILED_PATCH_TITLE: &str = match option_env!("VN_FORGE_PATCH_TITLE") {
    Some(v) if !v.is_empty() => v,
    _ => "vn-forge Patch",
};

const COMPILED_PATCH_VERSION: &str = match option_env!("VN_FORGE_PATCH_VERSION") {
    Some(v) if !v.is_empty() => v,
    _ => "1.0.0.0",
};

const COMPILED_EXE_NAME: &str = match option_env!("VN_FORGE_PATCH_FILENAME") {
    Some(v) if !v.is_empty() => v,
    _ => "vn-forge-patcher.exe",
};

#[cfg(target_os = "windows")]
mod win_dwm {
    use std::ffi::c_void;

    #[link(name = "user32")]
    extern "system" {
        fn GetActiveWindow() -> *mut c_void;
    }

    #[link(name = "dwmapi")]
    extern "system" {
        fn DwmSetWindowAttribute(
            hwnd: *mut c_void,
            dw_attribute: u32,
            pv_attribute: *const c_void,
            cb_attribute: u32,
        ) -> i32;
    }

    pub fn apply_dark_titlebar() {
        unsafe {
            let hwnd = GetActiveWindow();
            if hwnd.is_null() {
                return;
            }
            let dark: i32 = 1;
            let _ = DwmSetWindowAttribute(
                hwnd,
                20,
                &dark as *const i32 as *const c_void,
                std::mem::size_of::<i32>() as u32,
            );
            let caption_color: u32 = (23u32 << 16) | (18u32 << 8) | 18u32;
            let _ = DwmSetWindowAttribute(
                hwnd,
                35,
                &caption_color as *const u32 as *const c_void,
                std::mem::size_of::<u32>() as u32,
            );
        }
    }
}

#[derive(Clone, Copy, PartialEq, Eq)]
enum Tab {
    Install,
    Guide,
}

#[derive(Clone, Copy)]
struct Spring {
    value: f32,
    velocity: f32,
    response: f32,
}

impl Spring {
    fn new(initial: f32, response: f32) -> Self {
        Self {
            value: initial,
            velocity: 0.0,
            response,
        }
    }

    fn step(&mut self, target: f32, dt: f32) -> bool {
        let dt = dt.clamp(0.001, 0.05);
        let omega = 2.0 * std::f32::consts::PI / self.response.max(0.05);
        let x = self.value - target;
        let exp = (-omega * dt).exp();
        let new_x = (x + (self.velocity + omega * x) * dt) * exp;
        let new_v = (self.velocity - omega * (self.velocity + omega * x) * dt) * exp;
        self.value = target + new_x;
        self.velocity = new_v;

        let settled = (self.value - target).abs() < 0.0015 && self.velocity.abs() < 0.005;
        if settled {
            self.value = target;
            self.velocity = 0.0;
        }
        !settled
    }
}

fn semibold_family() -> FontFamily {
    FontFamily::Name("semibold".into())
}

fn short_version(ver: &str) -> String {
    let parts: Vec<&str> = ver.split('.').collect();
    if parts.len() == 4 && parts[3] == "0" {
        if parts[2] == "0" {
            return format!("v{}.{}", parts[0], parts[1]);
        }
        return format!("v{}.{}.{}", parts[0], parts[1], parts[2]);
    }
    format!("v{ver}")
}

fn sanitize_folder_suffix(title: &str) -> String {
    let cleaned: String = title
        .chars()
        .map(|c| {
            if matches!(c, '<' | '>' | ':' | '"' | '/' | '\\' | '|' | '?' | '*') {
                ' '
            } else {
                c
            }
        })
        .collect();
    cleaned.split_whitespace().collect::<Vec<_>>().join("_")
}

struct PatcherApp {
    dwm_applied: bool,
    ui_lang: Lang,
    tab: Tab,
    payload: Option<PayloadSource>,
    manifest: Option<PatchManifest>,
    manifest_error: Option<String>,
    selected_lang_idx: usize,
    src_path: String,
    dst_path: String,
    source_valid: Option<bool>,
    installing: bool,
    done: bool,
    error_msg: Option<String>,
    progress_target: f32,
    progress_spring: Spring,
    ui_lang_spring: Spring,
    tab_spring: Spring,
    pack_lang_spring: Spring,
    status_text: String,
    logs: Vec<String>,
    show_logs: bool,
    rx: Option<Receiver<ProgressEvent>>,
    icon_texture: Option<TextureHandle>,
}

impl PatcherApp {
    fn new(ctx: &egui::Context) -> Self {
        let (payload, manifest, manifest_error) = resolve_initial_payload();
        let ui_lang = manifest
            .as_ref()
            .map(|m| {
                if m.target_lang.to_ascii_lowercase().starts_with("es") {
                    Lang::Es
                } else {
                    Lang::En
                }
            })
            .unwrap_or(Lang::Es);

        let icon_texture = EMBEDDED_ICON_RGBA.and_then(|(bytes, w, h)| {
            if bytes.len() == (w as usize) * (h as usize) * 4 {
                let image = ColorImage::from_rgba_unmultiplied([w as usize, h as usize], bytes);
                Some(ctx.load_texture("game_badge_icon", image, TextureOptions::LINEAR))
            } else {
                None
            }
        });

        let ui_lang_pos = if ui_lang == Lang::Es { 0.0 } else { 1.0 };
        Self {
            dwm_applied: false,
            ui_lang,
            tab: Tab::Install,
            payload,
            manifest,
            manifest_error,
            selected_lang_idx: 0,
            src_path: String::new(),
            dst_path: String::new(),
            source_valid: None,
            installing: false,
            done: false,
            error_msg: None,
            progress_target: 0.0,
            progress_spring: Spring::new(0.0, 0.28),
            ui_lang_spring: Spring::new(ui_lang_pos, 0.22),
            tab_spring: Spring::new(0.0, 0.24),
            pack_lang_spring: Spring::new(0.0, 0.24),
            status_text: strings(ui_lang).status_ready.to_string(),
            logs: Vec::new(),
            show_logs: false,
            rx: None,
            icon_texture,
        }
    }

    fn reload_external_payload(&mut self, dir: PathBuf) {
        match load_manifest_from_dir(&dir) {
            Ok(m) => {
                self.payload = Some(PayloadSource::Directory(dir));
                self.manifest = Some(m);
                self.manifest_error = None;
                self.refresh_detection();
            }
            Err(e) => {
                self.manifest = None;
                self.manifest_error = Some(e);
                self.source_valid = None;
            }
        }
    }

    fn refresh_detection(&mut self) {
        let trimmed = self.src_path.trim();
        if trimmed.is_empty() {
            self.source_valid = None;
            return;
        }
        self.source_valid = self
            .manifest
            .as_ref()
            .map(|m| quick_check_source(Path::new(trimmed), m));
    }

    fn suggest_destination(&mut self) {
        if !self.dst_path.trim().is_empty() {
            return;
        }
        let src = Path::new(self.src_path.trim());
        if let (Some(parent), Some(manifest)) = (src.parent(), &self.manifest) {
            let langs = manifest.available_languages();
            let lang_tag = langs
                .get(self.selected_lang_idx)
                .map(|s| s.as_str())
                .unwrap_or(&manifest.target_lang)
                .to_uppercase();
            let base = sanitize_folder_suffix(manifest.display_title());
            let folder_name = format!("{base}_{lang_tag}");
            self.dst_path = parent.join(folder_name).to_string_lossy().into_owned();
        }
    }

    fn display_game_title(&self) -> String {
        if let Some(m) = &self.manifest {
            m.display_title().to_string()
        } else {
            COMPILED_PATCH_TITLE
                .trim_end_matches(" Patch")
                .trim()
                .to_string()
        }
    }

    fn start_install(&mut self) {
        let s = strings(self.ui_lang);
        let (Some(payload), Some(manifest)) = (self.payload.clone(), self.manifest.clone()) else {
            return;
        };
        let src_str = self.src_path.trim().to_string();
        let dst_str = self.dst_path.trim().to_string();

        if src_str.is_empty() || dst_str.is_empty() {
            self.error_msg = Some(s.err_missing_paths.to_string());
            self.status_text = s.err_missing_paths.to_string();
            return;
        }
        if src_str.eq_ignore_ascii_case(&dst_str) {
            self.error_msg = Some(s.err_same_dir.to_string());
            self.status_text = s.err_same_dir.to_string();
            return;
        }

        let selected_lang = if manifest.is_multilingual() {
            manifest
                .available_languages()
                .get(self.selected_lang_idx)
                .cloned()
        } else {
            None
        };

        self.installing = true;
        self.done = false;
        self.error_msg = None;
        self.progress_target = 0.04;
        self.logs.clear();
        self.status_text = s.installing_btn.to_string();

        let (tx, rx) = mpsc::channel();
        self.rx = Some(rx);
        let src_p = PathBuf::from(&src_str);
        let dst_p = PathBuf::from(&dst_str);

        thread::spawn(move || {
            let res = run_install(
                &src_p,
                &dst_p,
                &payload,
                &manifest,
                selected_lang.as_deref(),
                Some(tx.clone()),
            );
            let _ = tx.send(ProgressEvent::Finished(res));
        });
    }

    fn poll_worker(&mut self) {
        let mut finished: Option<Result<(), String>> = None;
        if let Some(rx) = &self.rx {
            while let Ok(ev) = rx.try_recv() {
                match ev {
                    ProgressEvent::Step { progress, message } => {
                        self.progress_target = progress;
                        self.status_text = message;
                    }
                    ProgressEvent::Log(line) => self.logs.push(line),
                    ProgressEvent::Finished(res) => finished = Some(res),
                }
            }
        }
        if let Some(res) = finished {
            self.installing = false;
            self.rx = None;
            let s = strings(self.ui_lang);
            match res {
                Ok(()) => {
                    self.done = true;
                    self.progress_target = 1.0;
                    if let Some(exe) = self.manifest.as_ref().and_then(|m| m.game_exe.as_deref()) {
                        self.status_text = match self.ui_lang {
                            Lang::Es => {
                                format!("{} {exe} en la carpeta de destino.", s.status_done_exe_prefix)
                            }
                            Lang::En => {
                                format!("{} {exe} in the destination folder.", s.status_done_exe_prefix)
                            }
                        };
                    } else {
                        self.status_text = s.status_done_generic.to_string();
                    }
                }
                Err(err) => {
                    self.error_msg = Some(err.clone());
                    self.status_text = format!("{} {err}", s.status_error_prefix);
                    self.show_logs = true;
                }
            }
        }
    }

    fn step_springs(&mut self, ctx: &egui::Context) {
        let dt = ctx.input(|i| i.unstable_dt).max(0.008);
        let mut animating = false;
        animating |= self.progress_spring.step(self.progress_target, dt);
        animating |= self
            .ui_lang_spring
            .step(if self.ui_lang == Lang::Es { 0.0 } else { 1.0 }, dt);
        animating |= self
            .tab_spring
            .step(if self.tab == Tab::Install { 0.0 } else { 1.0 }, dt);
        animating |= self
            .pack_lang_spring
            .step(self.selected_lang_idx as f32, dt);

        if animating || self.installing {
            ctx.request_repaint();
        }
    }

    fn render_header(&mut self, ui: &mut egui::Ui) {
        let s = strings(self.ui_lang);
        let title = self.display_game_title();
        let lang_summary = self
            .manifest
            .as_ref()
            .map(|m| m.available_languages().join(" / "))
            .unwrap_or_else(|| "Windows".to_string());
        let subtitle = format!("{} · {} · Windows 10/11", s.subtitle_prefix, lang_summary);
        let monogram = self
            .manifest
            .as_ref()
            .map(|m| m.monogram())
            .unwrap_or_else(|| "VN".to_string());

        ui.horizontal(|ui| {
            // Game icon or monogram squircle (40x40)
            let (badge_rect, _) = ui.allocate_exact_size(Vec2::new(40.0, 40.0), Sense::hover());
            let p = ui.painter();
            p.rect(
                badge_rect,
                CornerRadius::same(11),
                Color32::from_rgb(46, 24, 38),
                Stroke::new(1.0_f32, Color32::from_rgb(96, 44, 72)),
                StrokeKind::Inside,
            );
            if let Some(tex) = &self.icon_texture {
                let icon_rect = badge_rect.shrink(4.0);
                p.image(
                    tex.id(),
                    icon_rect,
                    Rect::from_min_max(Pos2::new(0.0, 0.0), Pos2::new(1.0, 1.0)),
                    Color32::WHITE,
                );
            } else {
                p.text(
                    badge_rect.center(),
                    egui::Align2::CENTER_CENTER,
                    &monogram,
                    FontId::new(15.0, semibold_family()),
                    ACCENT,
                );
            }

            ui.add_space(10.0);
            ui.vertical(|ui| {
                ui.spacing_mut().item_spacing.y = 2.0;
                ui.label(
                    RichText::new(&title)
                        .font(FontId::new(18.5, semibold_family()))
                        .color(LABEL_PRIMARY),
                );
                ui.label(RichText::new(subtitle).size(12.0).color(LABEL_SECONDARY));
            });

            ui.with_layout(egui::Layout::right_to_left(egui::Align::Center), |ui| {
                if let Some(idx) = segmented_control(
                    ui,
                    "ui_lang_seg",
                    &["ES", "EN"],
                    self.ui_lang_spring.value,
                    84.0,
                    28.0,
                    true,
                ) {
                    let next = if idx == 0 { Lang::Es } else { Lang::En };
                    if next != self.ui_lang {
                        self.ui_lang = next;
                        if !self.installing && !self.done && self.error_msg.is_none() {
                            self.status_text = strings(self.ui_lang).status_ready.to_string();
                        }
                    }
                }
            });
        });

        ui.add_space(12.0);
        let full_w = ui.available_width();
        if let Some(idx) = segmented_control(
            ui,
            "main_tab_seg",
            &[s.tab_install, s.tab_guide],
            self.tab_spring.value,
            full_w,
            34.0,
            true,
        ) {
            self.tab = if idx == 0 { Tab::Install } else { Tab::Guide };
        }
    }

    fn render_install_tab(&mut self, ui: &mut egui::Ui) {
        let s = strings(self.ui_lang);

        // Only show a payload picker if compiled without an embedded payload AND no payload was found
        if self.manifest.is_none() {
            glass_card(ui, |ui| {
                ui.horizontal(|ui| {
                    let err = self
                        .manifest_error
                        .as_deref()
                        .unwrap_or(s.payload_missing);
                    ui.label(RichText::new(err).size(12.0).color(STATUS_ERR));
                    ui.with_layout(egui::Layout::right_to_left(egui::Align::Center), |ui| {
                        if secondary_button(ui, s.pick_payload_btn, !self.installing, 128.0, 32.0)
                            .clicked()
                        {
                            if let Some(folder) = rfd::FileDialog::new().pick_folder() {
                                self.reload_external_payload(folder);
                            }
                        }
                    });
                });
            });
            ui.add_space(10.0);
        }

        // Card 1: Source & Destination paths
        glass_card(ui, |ui| {
            section_kicker(ui, s.src_label);
            ui.add_space(2.0);
            ui.label(RichText::new(s.src_hint).size(12.0).color(LABEL_SECONDARY));
            ui.add_space(8.0);

            let (src_changed, src_picked) = path_input_row(
                ui,
                &mut self.src_path,
                s.src_placeholder,
                s.browse_btn,
                !self.installing,
            );
            if let Some(folder) = src_picked {
                self.src_path = folder.to_string_lossy().into_owned();
                self.refresh_detection();
                self.suggest_destination();
            } else if src_changed {
                self.refresh_detection();
            }

            ui.add_space(6.0);
            match self.source_valid {
                None => status_dot_line(ui, LABEL_TERTIARY, s.detect_empty),
                Some(true) => status_dot_line(ui, STATUS_OK, s.detect_ok),
                Some(false) => status_dot_line(ui, STATUS_ERR, s.detect_invalid),
            }

            ui.add_space(12.0);
            subtle_divider(ui);
            ui.add_space(12.0);

            section_kicker(ui, s.dst_label);
            ui.add_space(2.0);
            ui.label(RichText::new(s.dst_hint).size(12.0).color(LABEL_SECONDARY));
            ui.add_space(8.0);

            let (_, dst_picked) = path_input_row(
                ui,
                &mut self.dst_path,
                s.dst_placeholder,
                s.browse_btn,
                !self.installing,
            );
            if let Some(folder) = dst_picked {
                self.dst_path = folder.to_string_lossy().into_owned();
            }
        });

        // Card 2 (Conditional): Only shown when the patch bundles multiple languages
        if let Some(manifest) = &self.manifest {
            if manifest.is_multilingual() {
                ui.add_space(10.0);
                let langs = manifest.available_languages();
                let labels: Vec<&str> = langs.iter().map(|s| s.as_str()).collect();
                glass_card(ui, |ui| {
                    section_kicker(ui, s.lang_section);
                    ui.add_space(8.0);
                    let full_w = ui.available_width();
                    if let Some(idx) = segmented_control(
                        ui,
                        "pack_lang_seg",
                        &labels,
                        self.pack_lang_spring.value,
                        full_w,
                        36.0,
                        !self.installing,
                    ) {
                        self.selected_lang_idx = idx;
                    }
                    ui.add_space(8.0);
                    ui.label(RichText::new(s.lang_hint).size(12.0).color(LABEL_SECONDARY));
                });
            }
        }

        ui.add_space(10.0);

        // Card 3: Action, sleek horizontal progress bar & collapsible details
        glass_card(ui, |ui| {
            let can_install = !self.installing
                && self.manifest.is_some()
                && self.source_valid == Some(true)
                && !self.dst_path.trim().is_empty();

            ui.horizontal(|ui| {
                let lbl = if self.installing {
                    s.installing_btn
                } else {
                    s.install_btn
                };
                if primary_button(ui, lbl, can_install, 176.0, 38.0).clicked() {
                    self.start_install();
                }

                if self.done {
                    ui.add_space(8.0);
                    if secondary_button(ui, s.open_folder_btn, true, 128.0, 38.0).clicked() {
                        let _ = Command::new("explorer").arg(self.dst_path.trim()).spawn();
                    }
                }

                ui.with_layout(egui::Layout::right_to_left(egui::Align::Center), |ui| {
                    if !self.logs.is_empty() {
                        let toggle = if self.show_logs { s.hide_log } else { s.show_log };
                        if ui
                            .add(
                                egui::Label::new(
                                    RichText::new(toggle).size(12.0).color(LABEL_SECONDARY),
                                )
                                .sense(Sense::click()),
                            )
                            .on_hover_cursor(egui::CursorIcon::PointingHand)
                            .clicked()
                        {
                            self.show_logs = !self.show_logs;
                        }
                    }
                });
            });

            if self.installing || self.done || self.progress_spring.value > 0.005 {
                ui.add_space(10.0);
                smooth_progress_bar(ui, self.progress_spring.value, self.done);
            }

            ui.add_space(8.0);
            let status_color = if self.error_msg.is_some() {
                STATUS_ERR
            } else if self.done {
                STATUS_OK
            } else {
                LABEL_SECONDARY
            };
            ui.label(RichText::new(&self.status_text).size(12.0).color(status_color));

            if self.show_logs && !self.logs.is_empty() {
                ui.add_space(8.0);
                egui::Frame::new()
                    .fill(SURFACE_WELL)
                    .stroke(Stroke::new(1.0_f32, BORDER_SUBTLE))
                    .corner_radius(CornerRadius::same(8))
                    .inner_margin(Margin::same(10))
                    .show(ui, |ui| {
                        egui::ScrollArea::vertical()
                            .max_height(115.0)
                            .stick_to_bottom(true)
                            .show(ui, |ui| {
                                for line in &self.logs {
                                    ui.label(
                                        RichText::new(line)
                                            .monospace()
                                            .size(11.5)
                                            .color(LABEL_SECONDARY),
                                    );
                                }
                            });
                    });
            }
        });
    }

    fn render_guide_tab(&mut self, ui: &mut egui::Ui) {
        let s = strings(self.ui_lang);

        glass_card(ui, |ui| {
            ui.label(
                RichText::new(s.guide_intro_title)
                    .font(FontId::new(15.0, semibold_family()))
                    .color(LABEL_PRIMARY),
            );
            ui.add_space(4.0);
            ui.label(RichText::new(s.guide_intro_body).size(12.5).color(LABEL_SECONDARY));

            ui.add_space(12.0);
            subtle_divider(ui);
            ui.add_space(12.0);

            ui.label(
                RichText::new(s.guide_req_title)
                    .font(FontId::new(14.0, semibold_family()))
                    .color(LABEL_PRIMARY),
            );
            ui.add_space(4.0);
            ui.label(RichText::new(s.guide_req_body).size(12.5).color(LABEL_SECONDARY));

            ui.add_space(12.0);
            subtle_divider(ui);
            ui.add_space(12.0);

            ui.label(
                RichText::new(s.guide_includes_title)
                    .font(FontId::new(14.0, semibold_family()))
                    .color(LABEL_PRIMARY),
            );
            ui.add_space(6.0);

            if let Some(m) = &self.manifest {
                let pack_line = match self.ui_lang {
                    Lang::Es => format!(
                        "Paquete {}: {} archivo(s) parcheado(s) y {} archivo(s) añadido(s) ({}).",
                        m.available_languages().join(" / "),
                        m.modified_files.len(),
                        m.added_files.len(),
                        if self.payload.as_ref().is_some_and(PayloadSource::is_embedded) {
                            "autocontenido en un solo .exe"
                        } else {
                            "payload externo"
                        }
                    ),
                    Lang::En => format!(
                        "Localization ({}): {} patched file(s) and {} added file(s) ({}).",
                        m.available_languages().join(" / "),
                        m.modified_files.len(),
                        m.added_files.len(),
                        if self.payload.as_ref().is_some_and(PayloadSource::is_embedded) {
                            "self-contained single .exe"
                        } else {
                            "external payload"
                        }
                    ),
                };
                status_dot_line(ui, ACCENT, &pack_line);
                if m.includes_locale_shim {
                    status_dot_line(ui, STATUS_OK, s.guide_inc_shim);
                }
            }
            status_dot_line(ui, LABEL_SECONDARY, s.guide_inc_clean_copy);
            status_dot_line(ui, LABEL_SECONDARY, s.guide_inc_verify);

            ui.add_space(12.0);
            subtle_divider(ui);
            ui.add_space(12.0);

            ui.label(
                RichText::new(s.guide_cli_title)
                    .font(FontId::new(14.0, semibold_family()))
                    .color(LABEL_PRIMARY),
            );
            ui.add_space(6.0);
            egui::Frame::new()
                .fill(SURFACE_WELL)
                .stroke(Stroke::new(1.0_f32, BORDER_SUBTLE))
                .corner_radius(CornerRadius::same(8))
                .inner_margin(Margin::same(10))
                .show(ui, |ui| {
                    let cli = format!(
                        "\"{COMPILED_EXE_NAME}\" --origen \"ORIGEN\" --destino \"DESTINO\""
                    );
                    ui.label(
                        RichText::new(cli)
                            .monospace()
                            .size(11.5)
                            .color(LABEL_SECONDARY),
                    );
                });
        });
    }
}

impl eframe::App for PatcherApp {
    fn update(&mut self, ctx: &egui::Context, _frame: &mut eframe::Frame) {
        #[cfg(target_os = "windows")]
        if !self.dwm_applied {
            win_dwm::apply_dark_titlebar();
            self.dwm_applied = true;
        }

        self.poll_worker();
        self.step_springs(ctx);

        let footer = format!(
            "{} · {}",
            COMPILED_PATCH_TITLE,
            short_version(COMPILED_PATCH_VERSION)
        );

        egui::CentralPanel::default()
            .frame(egui::Frame::new().fill(BG_CANVAS).inner_margin(Margin::symmetric(20, 16)))
            .show(ctx, |ui| {
                self.render_header(ui);
                ui.add_space(12.0);

                egui::ScrollArea::vertical()
                    .auto_shrink([false, false])
                    .show(ui, |ui| {
                        match self.tab {
                            Tab::Install => self.render_install_tab(ui),
                            Tab::Guide => self.render_guide_tab(ui),
                        }
                        ui.add_space(10.0);
                        ui.label(RichText::new(footer).size(11.0).color(LABEL_TERTIARY));
                    });
            });
    }
}

// ---------- Apple-inspired Custom Primitives (LOST-M Patch design) ----------

fn glass_card(ui: &mut egui::Ui, add_contents: impl FnOnce(&mut egui::Ui)) {
    let resp = egui::Frame::new()
        .fill(SURFACE_CARD)
        .stroke(Stroke::new(1.0_f32, BORDER_CARD))
        .corner_radius(CornerRadius::same(12))
        .inner_margin(Margin::symmetric(16, 13))
        .show(ui, |ui| {
            ui.set_width(ui.available_width());
            add_contents(ui);
        })
        .response;

    let r = resp.rect;
    ui.painter().line_segment(
        [
            Pos2::new(r.left() + 12.0, r.top() + 0.5),
            Pos2::new(r.right() - 12.0, r.top() + 0.5),
        ],
        Stroke::new(1.0_f32, SPECULAR_TOP),
    );
}

fn section_kicker(ui: &mut egui::Ui, text: &str) {
    ui.label(
        RichText::new(text)
            .font(FontId::new(11.0, semibold_family()))
            .color(LABEL_TERTIARY),
    );
}

fn subtle_divider(ui: &mut egui::Ui) {
    let (rect, _) = ui.allocate_exact_size(Vec2::new(ui.available_width(), 1.0), Sense::hover());
    ui.painter().line_segment(
        [
            Pos2::new(rect.left(), rect.center().y),
            Pos2::new(rect.right(), rect.center().y),
        ],
        Stroke::new(1.0_f32, BORDER_SUBTLE),
    );
}

fn status_dot_line(ui: &mut egui::Ui, color: Color32, text: &str) {
    ui.horizontal(|ui| {
        let (rect, _) = ui.allocate_exact_size(Vec2::new(8.0, 14.0), Sense::hover());
        ui.painter().circle_filled(rect.center(), 3.5, color);
        ui.add_space(4.0);
        ui.label(RichText::new(text).size(12.0).color(LABEL_SECONDARY));
    });
}

fn path_input_row(
    ui: &mut egui::Ui,
    value: &mut String,
    placeholder: &str,
    browse_label: &str,
    enabled: bool,
) -> (bool, Option<PathBuf>) {
    let btn_w = 92.0;
    let gap = 8.0;
    let row_h = 34.0;
    let field_w = (ui.available_width() - btn_w - gap).max(120.0);

    let mut changed = false;
    let mut picked = None;

    ui.horizontal(|ui| {
        ui.spacing_mut().item_spacing.x = gap;

        let (box_rect, box_resp) =
            ui.allocate_exact_size(Vec2::new(field_w, row_h), Sense::click());
        ui.painter()
            .rect_filled(box_rect, CornerRadius::same(8), SURFACE_WELL);

        let inner_rect = box_rect.shrink2(Vec2::new(10.0, 4.0));
        let mut child_ui = ui.new_child(
            egui::UiBuilder::new()
                .max_rect(inner_rect)
                .layout(egui::Layout::left_to_right(egui::Align::Center)),
        );
        let te_resp = child_ui.add(
            egui::TextEdit::singleline(value)
                .frame(false)
                .hint_text(RichText::new(placeholder).color(LABEL_TERTIARY))
                .desired_width(f32::INFINITY)
                .interactive(enabled),
        );
        if enabled && box_resp.clicked() {
            te_resp.request_focus();
        }
        if te_resp.changed() {
            changed = true;
        }

        let stroke_col = if te_resp.has_focus() {
            ACCENT
        } else if te_resp.hovered() || box_resp.hovered() {
            SPECULAR_PILL
        } else {
            BORDER_CARD
        };
        ui.painter().rect_stroke(
            box_rect,
            CornerRadius::same(8),
            Stroke::new(1.0_f32, stroke_col),
            StrokeKind::Inside,
        );
        if secondary_button(ui, browse_label, enabled, btn_w, row_h).clicked() {
            picked = rfd::FileDialog::new().pick_folder();
        }
    });

    (changed, picked)
}

fn segmented_control(
    ui: &mut egui::Ui,
    id_salt: &str,
    labels: &[&str],
    spring_pos: f32,
    width: f32,
    height: f32,
    enabled: bool,
) -> Option<usize> {
    let n = labels.len().max(1);
    let (rect, _) = ui.allocate_exact_size(Vec2::new(width, height), Sense::hover());
    let painter = ui.painter();

    painter.rect(
        rect,
        CornerRadius::same(9),
        SURFACE_WELL,
        Stroke::new(1.0_f32, BORDER_SUBTLE),
        StrokeKind::Inside,
    );

    let pad = 3.0;
    let inner = rect.shrink(pad);
    let seg_w = inner.width() / (n as f32);

    let clamped = spring_pos.clamp(0.0, (n - 1) as f32);
    let thumb_x = inner.left() + clamped * seg_w;
    let thumb_rect = Rect::from_min_size(
        Pos2::new(thumb_x, inner.top()),
        Vec2::new(seg_w, inner.height()),
    );
    painter.rect(
        thumb_rect,
        CornerRadius::same(6),
        SURFACE_PILL,
        Stroke::new(1.0_f32, SPECULAR_PILL),
        StrokeKind::Inside,
    );

    let mut clicked_idx = None;
    for (i, &label) in labels.iter().enumerate() {
        let seg_rect = Rect::from_min_size(
            Pos2::new(inner.left() + (i as f32) * seg_w, inner.top()),
            Vec2::new(seg_w, inner.height()),
        );
        let id = ui.id().with((id_salt, i));
        let sense = if enabled { Sense::click() } else { Sense::hover() };
        let resp = ui.interact(seg_rect, id, sense);
        if enabled && resp.hovered() {
            ui.ctx().set_cursor_icon(egui::CursorIcon::PointingHand);
        }
        let is_selected = (clamped - i as f32).abs() < 0.5;
        let text_color = if is_selected {
            LABEL_PRIMARY
        } else if enabled && resp.hovered() {
            Color32::from_rgb(208, 208, 222)
        } else {
            LABEL_SECONDARY
        };
        let font = if is_selected {
            FontId::new(13.0, semibold_family())
        } else {
            FontId::proportional(13.0)
        };
        painter.text(
            seg_rect.center(),
            egui::Align2::CENTER_CENTER,
            label,
            font,
            text_color,
        );
        if enabled && resp.clicked() {
            clicked_idx = Some(i);
        }
    }
    clicked_idx
}

fn primary_button(
    ui: &mut egui::Ui,
    label: &str,
    enabled: bool,
    width: f32,
    height: f32,
) -> egui::Response {
    let (rect, resp) = ui.allocate_exact_size(
        Vec2::new(width, height),
        if enabled { Sense::click() } else { Sense::hover() },
    );
    if enabled && resp.hovered() {
        ui.ctx().set_cursor_icon(egui::CursorIcon::PointingHand);
    }
    let pressed = enabled && resp.is_pointer_button_down_on();
    let draw_rect = if pressed { rect.shrink(1.0) } else { rect };
    let fill = if !enabled {
        ACCENT_DISABLED_BG
    } else if pressed {
        ACCENT_PRESS
    } else if resp.hovered() {
        ACCENT_HOVER
    } else {
        ACCENT
    };
    let p = ui.painter();
    p.rect(
        draw_rect,
        CornerRadius::same(9),
        fill,
        Stroke::new(
            1.0_f32,
            if enabled {
                Color32::from_rgb(245, 114, 166)
            } else {
                Color32::from_rgb(76, 52, 66)
            },
        ),
        StrokeKind::Inside,
    );
    p.text(
        draw_rect.center(),
        egui::Align2::CENTER_CENTER,
        label,
        FontId::new(13.5, semibold_family()),
        if enabled {
            Color32::WHITE
        } else {
            ACCENT_DISABLED_FG
        },
    );
    resp
}

fn secondary_button(
    ui: &mut egui::Ui,
    label: &str,
    enabled: bool,
    width: f32,
    height: f32,
) -> egui::Response {
    let (rect, resp) = ui.allocate_exact_size(
        Vec2::new(width, height),
        if enabled { Sense::click() } else { Sense::hover() },
    );
    if enabled && resp.hovered() {
        ui.ctx().set_cursor_icon(egui::CursorIcon::PointingHand);
    }
    let pressed = enabled && resp.is_pointer_button_down_on();
    let draw_rect = if pressed { rect.shrink(0.5) } else { rect };
    let fill = if !enabled {
        SURFACE_WELL
    } else if pressed {
        Color32::from_rgb(34, 34, 44)
    } else if resp.hovered() {
        SURFACE_PILL_HOVER
    } else {
        SURFACE_PILL
    };
    let p = ui.painter();
    p.rect(
        draw_rect,
        CornerRadius::same(8),
        fill,
        Stroke::new(1.0_f32, SPECULAR_TOP),
        StrokeKind::Inside,
    );
    p.text(
        draw_rect.center(),
        egui::Align2::CENTER_CENTER,
        label,
        FontId::new(12.5, semibold_family()),
        if enabled { LABEL_PRIMARY } else { LABEL_TERTIARY },
    );
    resp
}

fn smooth_progress_bar(ui: &mut egui::Ui, value: f32, done: bool) {
    let v = value.clamp(0.0, 1.0);
    let (rect, _) = ui.allocate_exact_size(Vec2::new(ui.available_width(), 7.0), Sense::hover());
    let p = ui.painter();
    p.rect_filled(rect, CornerRadius::same(4), SURFACE_WELL);
    let fill_w = (rect.width() * v).max(if v > 0.0 { 7.0 } else { 0.0 });
    if fill_w > 0.0 {
        let fill_rect = Rect::from_min_size(rect.min, Vec2::new(fill_w, rect.height()));
        p.rect_filled(
            fill_rect,
            CornerRadius::same(4),
            if done { STATUS_OK } else { ACCENT },
        );
    }
}

fn configure_system_fonts(ctx: &egui::Context) {
    let mut fonts = FontDefinitions::default();
    let mut has_segoe = false;
    if let Ok(bytes) = std::fs::read(r"C:\Windows\Fonts\segoeui.ttf") {
        fonts
            .font_data
            .insert("segoe_ui".to_owned(), FontData::from_owned(bytes).into());
        if let Some(fam) = fonts.families.get_mut(&FontFamily::Proportional) {
            fam.insert(0, "segoe_ui".to_owned());
        }
        has_segoe = true;
    }
    if let Ok(bytes) = std::fs::read(r"C:\Windows\Fonts\seguisb.ttf") {
        fonts
            .font_data
            .insert("segoe_sb".to_owned(), FontData::from_owned(bytes).into());
        let mut chain = vec!["segoe_sb".to_owned()];
        if has_segoe {
            chain.push("segoe_ui".to_owned());
        }
        fonts.families.insert(semibold_family(), chain);
    } else if has_segoe {
        fonts
            .families
            .insert(semibold_family(), vec!["segoe_ui".to_owned()]);
    } else {
        let fallback = fonts
            .families
            .get(&FontFamily::Proportional)
            .cloned()
            .unwrap_or_default();
        fonts.families.insert(semibold_family(), fallback);
    }
    if let Ok(bytes) = std::fs::read(r"C:\Windows\Fonts\consola.ttf") {
        fonts
            .font_data
            .insert("consolas".to_owned(), FontData::from_owned(bytes).into());
        if let Some(fam) = fonts.families.get_mut(&FontFamily::Monospace) {
            fam.insert(0, "consolas".to_owned());
        }
    }
    ctx.set_fonts(fonts);
}

fn apply_apple_dark_visuals(ctx: &egui::Context) {
    let mut visuals = egui::Visuals::dark();
    visuals.window_fill = BG_CANVAS;
    visuals.panel_fill = BG_CANVAS;
    visuals.extreme_bg_color = SURFACE_WELL;
    visuals.widgets.noninteractive.bg_fill = SURFACE_CARD;
    visuals.widgets.noninteractive.fg_stroke = Stroke::new(1.0_f32, LABEL_PRIMARY);
    visuals.widgets.inactive.bg_fill = SURFACE_WELL;
    visuals.widgets.inactive.weak_bg_fill = SURFACE_WELL;
    visuals.widgets.inactive.bg_stroke = Stroke::new(1.0_f32, BORDER_CARD);
    visuals.widgets.inactive.corner_radius = CornerRadius::same(8);
    visuals.widgets.hovered.bg_stroke = Stroke::new(1.0_f32, SPECULAR_PILL);
    visuals.widgets.active.bg_stroke = Stroke::new(1.0_f32, ACCENT);
    visuals.selection.bg_fill = Color32::from_rgb(104, 38, 68);
    visuals.selection.stroke = Stroke::new(1.0_f32, ACCENT);
    ctx.set_visuals(visuals);
}

fn try_run_cli() -> Option<i32> {
    let args: Vec<String> = std::env::args().collect();
    let mut src: Option<PathBuf> = None;
    let mut dst: Option<PathBuf> = None;
    let mut lang: Option<String> = None;

    let mut i = 1;
    while i < args.len() {
        match args[i].as_str() {
            "--origen" | "--source" | "-s" if i + 1 < args.len() => {
                src = Some(PathBuf::from(&args[i + 1]));
                i += 2;
            }
            "--destino" | "--dest" | "-d" if i + 1 < args.len() => {
                dst = Some(PathBuf::from(&args[i + 1]));
                i += 2;
            }
            "--lang" | "-l" if i + 1 < args.len() => {
                lang = Some(args[i + 1].clone());
                i += 2;
            }
            _ => i += 1,
        }
    }

    if let (Some(s), Some(d)) = (src, dst) {
        let (payload_opt, manifest_opt, err) = resolve_initial_payload();
        let (Some(payload), Some(manifest)) = (payload_opt, manifest_opt) else {
            eprintln!(
                "ERROR: {}",
                err.unwrap_or_else(|| "No embedded or local payload found.".to_string())
            );
            return Some(1);
        };
        match run_install(&s, &d, &payload, &manifest, lang.as_deref(), None) {
            Ok(()) => Some(0),
            Err(e) => {
                eprintln!("ERROR: {e}");
                Some(1)
            }
        }
    } else {
        None
    }
}

fn main() -> eframe::Result<()> {
    if let Some(code) = try_run_cli() {
        std::process::exit(code);
    }

    let mut viewport = egui::ViewportBuilder::default()
        .with_title(COMPILED_PATCH_TITLE)
        .with_inner_size([680.0, 620.0])
        .with_min_inner_size([580.0, 520.0]);

    if let Some((bytes, w, h)) = EMBEDDED_ICON_RGBA {
        if bytes.len() == (w as usize) * (h as usize) * 4 {
            viewport = viewport.with_icon(egui::IconData {
                rgba: bytes.to_vec(),
                width: w,
                height: h,
            });
        }
    }

    let options = eframe::NativeOptions {
        viewport,
        ..Default::default()
    };

    eframe::run_native(
        COMPILED_PATCH_TITLE,
        options,
        Box::new(|cc| {
            configure_system_fonts(&cc.egui_ctx);
            apply_apple_dark_visuals(&cc.egui_ctx);
            Ok(Box::new(PatcherApp::new(&cc.egui_ctx)))
        }),
    )
}
