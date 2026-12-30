#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

mod engine;
mod i18n;

use eframe::egui::{self, Color32, CornerRadius, Margin, RichText, Stroke, Vec2};
use engine::{
    load_manifest, locate_default_payload_dir, quick_check_source, run_install, PatchManifest,
    ProgressEvent,
};
use i18n::{strings, Lang};
use std::path::PathBuf;
use std::process::Command;
use std::sync::mpsc::{self, Receiver};
use std::thread;

const BG_CANVAS: Color32 = Color32::from_rgb(18, 18, 23);
const SURFACE_CARD: Color32 = Color32::from_rgb(27, 27, 34);
const SURFACE_WELL: Color32 = Color32::from_rgb(19, 19, 25);
const BORDER_CARD: Color32 = Color32::from_rgb(44, 44, 56);
const ACCENT: Color32 = Color32::from_rgb(228, 72, 134);
const LABEL_PRIMARY: Color32 = Color32::from_rgb(244, 244, 248);
const LABEL_SECONDARY: Color32 = Color32::from_rgb(154, 154, 170);
const STATUS_OK: Color32 = Color32::from_rgb(52, 211, 153);
const STATUS_ERR: Color32 = Color32::from_rgb(248, 113, 133);

const COMPILED_PATCH_TITLE: &str = match option_env!("VN_FORGE_PATCH_TITLE") {
    Some(v) if !v.is_empty() => v,
    _ => "vn-forge Patcher",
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
        if (self.value - target).abs() < 0.0015 && self.velocity.abs() < 0.005 {
            self.value = target;
            self.velocity = 0.0;
            false
        } else {
            true
        }
    }
}

struct PatcherApp {
    lang: Lang,
    payload_dir: Option<PathBuf>,
    manifest: Option<PatchManifest>,
    manifest_error: Option<String>,
    source_path: String,
    dest_path: String,
    installing: bool,
    target_progress: f32,
    progress_spring: Spring,
    status_message: String,
    logs: Vec<String>,
    finished_ok: bool,
    last_error: Option<String>,
    rx: Option<Receiver<ProgressEvent>>,
    dwm_applied: bool,
}

impl PatcherApp {
    fn new() -> Self {
        let payload_dir = locate_default_payload_dir();
        let (manifest, manifest_error) = match &payload_dir {
            Some(dir) => match load_manifest(dir) {
                Ok(m) => (Some(m), None),
                Err(e) => (None, Some(e)),
            },
            None => (None, None),
        };

        Self {
            lang: Lang::Es,
            payload_dir,
            manifest,
            manifest_error,
            source_path: String::new(),
            dest_path: String::new(),
            installing: false,
            target_progress: 0.0,
            progress_spring: Spring::new(0.0, 0.28),
            status_message: String::new(),
            logs: Vec::new(),
            finished_ok: false,
            last_error: None,
            rx: None,
            dwm_applied: false,
        }
    }

    fn reload_payload(&mut self, dir: PathBuf) {
        match load_manifest(&dir) {
            Ok(m) => {
                self.payload_dir = Some(dir);
                self.manifest = Some(m);
                self.manifest_error = None;
            }
            Err(e) => {
                self.manifest = None;
                self.manifest_error = Some(e);
            }
        }
    }

    fn start_install(&mut self) {
        let (Some(payload_dir), Some(manifest)) = (self.payload_dir.clone(), self.manifest.clone())
        else {
            return;
        };
        let src = PathBuf::from(self.source_path.trim());
        let dst = PathBuf::from(self.dest_path.trim());
        let (tx, rx) = mpsc::channel();

        self.installing = true;
        self.finished_ok = false;
        self.last_error = None;
        self.target_progress = 0.02;
        self.logs.clear();
        self.rx = Some(rx);

        thread::spawn(move || {
            let res = run_install(&src, &dst, &payload_dir, &manifest, Some(tx.clone()));
            let _ = tx.send(ProgressEvent::Finished(res));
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

        if let Some(rx) = &self.rx {
            let mut done = false;
            while let Ok(ev) = rx.try_recv() {
                match ev {
                    ProgressEvent::Step { progress, message } => {
                        self.target_progress = progress;
                        self.status_message = message;
                    }
                    ProgressEvent::Log(line) => self.logs.push(line),
                    ProgressEvent::Finished(res) => {
                        self.installing = false;
                        done = true;
                        match res {
                            Ok(()) => {
                                self.target_progress = 1.0;
                                self.finished_ok = true;
                                self.last_error = None;
                            }
                            Err(err) => {
                                self.finished_ok = false;
                                self.last_error = Some(err.clone());
                                self.logs.push(format!("ERROR: {err}"));
                            }
                        }
                    }
                }
            }
            if done {
                self.rx = None;
            }
            ctx.request_repaint();
        }

        let dt = ctx.input(|i| i.stable_dt);
        if self.progress_spring.step(self.target_progress, dt) {
            ctx.request_repaint();
        }

        let t = strings(self.lang);

        let mut visuals = egui::Visuals::dark();
        visuals.panel_fill = BG_CANVAS;
        visuals.extreme_bg_color = SURFACE_WELL;
        visuals.widgets.noninteractive.bg_fill = SURFACE_CARD;
        ctx.set_visuals(visuals);

        egui::CentralPanel::default()
            .frame(egui::Frame::new().fill(BG_CANVAS).inner_margin(Margin::same(20)))
            .show(ctx, |ui| {
                ui.horizontal(|ui| {
                    let heading = self
                        .manifest
                        .as_ref()
                        .map(|m| format!("{} — Patch", m.display_title()))
                        .unwrap_or_else(|| COMPILED_PATCH_TITLE.to_string());
                    ui.label(RichText::new(heading).size(22.0).strong().color(LABEL_PRIMARY));
                    ui.with_layout(egui::Layout::right_to_left(egui::Align::Center), |ui| {
                        if ui.selectable_label(self.lang == Lang::En, "EN").clicked() {
                            self.lang = Lang::En;
                        }
                        if ui.selectable_label(self.lang == Lang::Es, "ES").clicked() {
                            self.lang = Lang::Es;
                        }
                    });
                });
                ui.label(RichText::new(t.app_subtitle).size(12.5).color(LABEL_SECONDARY));
                ui.add_space(12.0);

                egui::Frame::new()
                    .fill(SURFACE_CARD)
                    .stroke(Stroke::new(1.0_f32, BORDER_CARD))
                    .corner_radius(CornerRadius::same(10))
                    .inner_margin(Margin::same(12))
                    .show(ui, |ui| {
                        ui.horizontal(|ui| {
                            if let Some(m) = &self.manifest {
                                ui.label(
                                    RichText::new(format!(
                                        "{}: {} ({}) · {} mod / {} add",
                                        t.payload_loaded,
                                        m.display_title(),
                                        m.target_lang,
                                        m.modified_files.len(),
                                        m.added_files.len()
                                    ))
                                    .color(STATUS_OK)
                                    .strong(),
                                );
                            } else {
                                let msg = self
                                    .manifest_error
                                    .as_deref()
                                    .unwrap_or(t.payload_missing);
                                ui.label(RichText::new(msg).color(STATUS_ERR));
                            }
                            ui.with_layout(egui::Layout::right_to_left(egui::Align::Center), |ui| {
                                if ui
                                    .add_enabled(!self.installing, egui::Button::new(t.pick_payload))
                                    .clicked()
                                {
                                    if let Some(folder) = rfd::FileDialog::new().pick_folder() {
                                        self.reload_payload(folder);
                                    }
                                }
                            });
                        });
                    });

                ui.add_space(12.0);

                egui::Frame::new()
                    .fill(SURFACE_CARD)
                    .stroke(Stroke::new(1.0_f32, BORDER_CARD))
                    .corner_radius(CornerRadius::same(10))
                    .inner_margin(Margin::same(14))
                    .show(ui, |ui| {
                        ui.label(RichText::new(t.source_label).color(LABEL_PRIMARY).strong());
                        ui.horizontal(|ui| {
                            ui.add_enabled(
                                !self.installing,
                                egui::TextEdit::singleline(&mut self.source_path)
                                    .desired_width(ui.available_width() - 90.0),
                            );
                            if ui
                                .add_enabled(!self.installing, egui::Button::new(t.browse))
                                .clicked()
                            {
                                if let Some(folder) = rfd::FileDialog::new().pick_folder() {
                                    self.source_path = folder.display().to_string();
                                }
                            }
                        });

                        if let Some(m) = &self.manifest {
                            if !self.source_path.trim().is_empty() {
                                let ok =
                                    quick_check_source(PathBuf::from(&self.source_path).as_path(), m);
                                let (txt, col) = if ok {
                                    (t.source_ok, STATUS_OK)
                                } else {
                                    (t.source_mismatch, STATUS_ERR)
                                };
                                ui.label(RichText::new(txt).size(12.0).color(col));
                            }
                        }

                        ui.add_space(10.0);
                        ui.label(RichText::new(t.dest_label).color(LABEL_PRIMARY).strong());
                        ui.horizontal(|ui| {
                            ui.add_enabled(
                                !self.installing,
                                egui::TextEdit::singleline(&mut self.dest_path)
                                    .desired_width(ui.available_width() - 90.0),
                            );
                            if ui
                                .add_enabled(!self.installing, egui::Button::new(t.browse))
                                .clicked()
                            {
                                if let Some(folder) = rfd::FileDialog::new().pick_folder() {
                                    self.dest_path = folder.display().to_string();
                                }
                            }
                        });
                    });

                ui.add_space(14.0);

                let same_path = !self.source_path.trim().is_empty()
                    && self.source_path.trim().eq_ignore_ascii_case(self.dest_path.trim());
                let can_install = !self.installing
                    && self.manifest.is_some()
                    && !self.source_path.trim().is_empty()
                    && !self.dest_path.trim().is_empty()
                    && !same_path;

                if same_path {
                    ui.label(RichText::new(t.dest_same_as_source).color(STATUS_ERR));
                }

                ui.horizontal(|ui| {
                    let btn_label = if self.installing {
                        t.installing
                    } else {
                        t.install_btn
                    };
                    let btn =
                        egui::Button::new(RichText::new(btn_label).strong().color(Color32::WHITE))
                            .fill(if can_install {
                                ACCENT
                            } else {
                                Color32::from_rgb(56, 38, 48)
                            })
                            .min_size(Vec2::new(150.0, 34.0));
                    if ui.add_enabled(can_install, btn).clicked() {
                        self.start_install();
                    }

                    if self.finished_ok && ui.button(t.open_dest).clicked() {
                        #[cfg(target_os = "windows")]
                        let _ = Command::new("explorer").arg(&self.dest_path).spawn();
                    }
                });

                ui.add_space(10.0);
                let progress_bar = egui::ProgressBar::new(self.progress_spring.value)
                    .show_percentage()
                    .fill(ACCENT);
                ui.add(progress_bar);

                if self.finished_ok {
                    ui.label(RichText::new(t.done_ok).color(STATUS_OK).strong());
                } else if let Some(err) = &self.last_error {
                    ui.label(RichText::new(err).color(STATUS_ERR));
                } else if !self.status_message.is_empty() {
                    ui.label(RichText::new(&self.status_message).color(LABEL_SECONDARY));
                } else {
                    ui.label(RichText::new(t.ready_hint).color(LABEL_SECONDARY));
                }

                ui.add_space(10.0);
                ui.label(RichText::new(t.log_title).size(12.0).color(LABEL_SECONDARY));
                egui::Frame::new()
                    .fill(SURFACE_WELL)
                    .stroke(Stroke::new(1.0_f32, BORDER_CARD))
                    .corner_radius(CornerRadius::same(8))
                    .inner_margin(Margin::same(8))
                    .show(ui, |ui| {
                        egui::ScrollArea::vertical()
                            .max_height(130.0)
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
            });
    }
}

fn main() -> eframe::Result<()> {
    let options = eframe::NativeOptions {
        viewport: egui::ViewportBuilder::default()
            .with_inner_size([620.0, 520.0])
            .with_min_inner_size([540.0, 460.0])
            .with_title(COMPILED_PATCH_TITLE),
        ..Default::default()
    };
    eframe::run_native(
        COMPILED_PATCH_TITLE,
        options,
        Box::new(|_cc| Ok(Box::new(PatcherApp::new()))),
    )
}
