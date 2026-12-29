use std::sync::Arc;
use ump_protocol::{Handler, InputValue, JsonType, Manifest, Provisioner, Ref, Runtime, Task};

fn main() -> Result<(), Box<dyn std::error::Error>> {
    let provisioner: Provisioner = Arc::new(|capability| {
        if capability != "text.count_words" {
            return None;
        }
        println!("Provisioning trusted local word-count fixture");
        let manifest = Manifest::new(
            "word-count",
            "0.1.0",
            capability,
            [("text", JsonType::String)],
            [("words", JsonType::Number)],
        );
        let handler: Handler = Arc::new(|data| {
            let words = data["text"].as_str().unwrap().split_whitespace().count();
            Ok(serde_json::json!({"words": words}))
        });
        Some((manifest, handler))
    });
    let mut runtime = Runtime::new(Some(provisioner));
    let normalize = Manifest::new(
        "normalize",
        "0.1.0",
        "text.normalize",
        [("text", JsonType::String)],
        [("text", JsonType::String)],
    );
    let normalize_handler: Handler = Arc::new(|data| {
        Ok(
            serde_json::json!({"text": data["text"].as_str().unwrap().split_whitespace().collect::<Vec<_>>().join(" ")}),
        )
    });
    runtime.register(normalize, normalize_handler)?;
    let workflow = vec![
        Task::new(
            "a",
            "text.normalize",
            [(
                "text",
                InputValue::Literal(serde_json::json!(" UMP   connects services ")),
            )],
        ),
        Task::new(
            "b",
            "text.count_words",
            [("text", InputValue::Ref(Ref::new("a", "text")))],
        ),
    ];
    for _ in 0..2 {
        let result = runtime.run(&workflow)?;
        let artifact = &runtime.artifacts[&result["b"]];
        println!("{}", serde_json::to_string(artifact)?);
    }
    println!("Completion events: {}", runtime.events.len());
    Ok(())
}
