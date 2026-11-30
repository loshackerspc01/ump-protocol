from ump import Manifest, Runtime, Task, Ref


def provision(capability):
    if capability == "text.count_words":
        print("Provisioning trusted local word-count fixture")
        return (Manifest("word-count", "0.1.0", capability, {"text": str}, {"words": int}),
                lambda data: {"words": len(data["text"].split())})


runtime = Runtime(provision)
runtime.register(Manifest("normalize", "0.1.0", "text.normalize", {"text": str}, {"text": str}),
                 lambda data: {"text": " ".join(data["text"].split())})
workflow = [Task("a", "text.normalize", {"text": " UMP   connects services "}),
            Task("b", "text.count_words", {"text": Ref("a", "text")})]
for _ in range(2):
    result = runtime.run(workflow)
    print(runtime.artifacts[result["b"]])
print(f"Completion events: {len(runtime.events)}")
