//! The panel docked in an app's own window (ScriptAI). In a process of its own: the host is set once for all.
use adzim_agent::{Host, compose, docked, set_host, typing};
use egui::{Event, PointerButton, Pos2, Rect, pos2, vec2};

fn frame(ctx: &egui::Context, events: Vec<Event>) -> f32 {
    let screen_rect = Some(Rect::from_min_size(Pos2::ZERO, vec2(1000.0, 800.0)));
    let raw = egui::RawInput {
        screen_rect,
        events,
        ..Default::default()
    };
    let mut width = 0.0;
    let mut out = ctx.run_ui(raw, |ui| {
        let room = Rect::from_min_size(pos2(600.0, 40.0), vec2(320.0, 700.0));
        ui.scope_builder(egui::UiBuilder::new().max_rect(room), |ui| {
            docked(ui, "ScriptAI");
            width = ui.min_rect().width();
        });
    });
    out.textures_delta.clear();
    width
}

#[test]
fn the_robot_has_a_sound_switch_and_words_can_be_put_in_the_box() {
    let dir = std::env::temp_dir().join(format!("agent-docked-{}", std::process::id()));
    std::fs::create_dir_all(&dir).unwrap();
    set_host(Host {
        dir: dir.clone(),
        cli: "none".into(),
        out: dir.clone(),
        path: Default::default(),
    });
    let ctx = egui::Context::default();
    for _ in 0..3 {
        assert!(frame(&ctx, vec![]) <= 320.5, "it keeps to its room");
    }
    // the robot's middle is 17 in and 22 down; the switch is on its lower right edge
    let pos = pos2(600.0 + 17.0 + 12.0, 40.0 + 22.0 + 12.0);
    let heard = || {
        let t = std::fs::read_to_string(dir.join("alerts.json")).unwrap_or_default();
        !t.replace(' ', "").contains("\"sound\":false")
    };
    assert!(heard());
    for want in [false, true] {
        frame(&ctx, vec![Event::PointerMoved(pos)]);
        for pressed in [true, false] {
            let (button, modifiers) = (PointerButton::Primary, egui::Modifiers::NONE);
            frame(
                &ctx,
                vec![Event::PointerButton {
                    pos,
                    button,
                    pressed,
                    modifiers,
                }],
            );
        }
        frame(&ctx, vec![]);
        assert_eq!(heard(), want);
    }
    let _ = std::fs::remove_dir_all(&dir);
    compose("ScriptAI", "Continue.");
    let _ = typing();
}
