# Healer Kotlin runtime

`HealerModel.kt` runs the custom HLR1 byte model locally on the JVM and uses Kotlin and Java standard libraries only. It reads the same checkpoint as the Python runtime. This is an experimental inference component. It is not yet integrated into the Android app or validated on a phone.

With a Kotlin compiler and JDK available, compile and run from this directory:

```sh
kotlinc -jvm-target 1.8 HealerModel.kt HealerCli.kt -include-runtime -d /tmp/healer-mobile.jar
java -jar /tmp/healer-mobile.jar --next /path/to/checkpoint.hlr 'Example prompt'
java -jar /tmp/healer-mobile.jar /path/to/checkpoint.hlr 'Example prompt' 64
```

`--next` prints the highest scoring token id, including the two reserved tokens, for parity checks. Text generation stops on either reserved token. `generateBytes` returns raw bytes. `generate` replaces invalid UTF-8 with the replacement character.

For Android, include `HealerModel.kt` in the app source and bundle the trained `.hlr` file in assets. Here is the load and preview call, intended to run on a worker thread:

```kotlin
val model = context.assets.open("healer.hlr").use { HealerModel.load(it) }
val preview = model.generate("Example prompt", maxNewTokens = 64)
```

The component rejects malformed files, non-finite or extreme weights, and extra trailing data. It supports dimensions up to 256, prompts up to 2,048 UTF-8 bytes, and at most 512 generated tokens per call. Treat every reply from an experimental checkpoint as unreviewed output. Deployment needs quality, safety, and performance checks on the target phone.
