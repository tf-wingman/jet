use std::{env, fs, path::PathBuf, process::Command};

fn main() {
    if env::var("CARGO_CFG_TARGET_OS").as_deref() != Ok("linux") {
        return;
    }
    let root = PathBuf::from(env::var_os("CARGO_MANIFEST_DIR").unwrap()).join("../..");
    let icon = root.join("assets/logo/ios/AppIcon.svg");
    let cockpit = root.join("assets/logo/pilot-cockpit.svg");
    for path in [&icon, &cockpit] {
        println!("cargo:rerun-if-changed={}", path.display());
    }
    let output = PathBuf::from(env::var_os("OUT_DIR").unwrap());
    fs::copy(icon, output.join("app.svg")).expect("Copy the application icon");

    // Clip the supplied illustration to its circular viewport, including its rim.
    let source = fs::read_to_string(cockpit).expect("Read the cockpit logo");
    let (header, body) = source.split_once('>').expect("SVG root element");
    let (body, _) = body.rsplit_once("</svg>").expect("SVG closing element");
    let badge = format!(
        "{header}><defs><clipPath id=\"jet-badge-circle\">\
         <circle cx=\"600\" cy=\"600\" r=\"575.5\"/>\
         </clipPath></defs><g clip-path=\"url(#jet-badge-circle)\">{body}</g></svg>"
    );
    fs::write(output.join("cockpit.svg"), badge).expect("Write the clipped cockpit logo");
    let manifest = output.join("branding.gresource.xml");
    fs::write(
        &manifest,
        "<gresources><gresource prefix=\"/org/jet/Jet/icons\">\
         <file alias=\"scalable/apps/org.jet.Jet.svg\">app.svg</file>\
         <file alias=\"scalable/apps/org.jet.Jet.Badge.svg\">cockpit.svg</file>\
         </gresource></gresources>",
    )
    .expect("Write the branding resource manifest");
    let status = Command::new("glib-compile-resources")
        .arg(&manifest)
        .arg("--sourcedir")
        .arg(&output)
        .arg("--target")
        .arg(output.join("jet.gresource"))
        .status()
        .expect("Run glib-compile-resources from the GTK development tools");
    assert!(status.success(), "Compile Jet's branding resources");
}
