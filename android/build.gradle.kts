buildscript {
    dependencies {
        // The Android plugin brings its own, older Kotlin; keep this in step with the Compose plugin below.
        classpath("org.jetbrains.kotlin:kotlin-gradle-plugin:2.4.21")
    }
}

plugins {
    id("com.android.application") version "9.5.3" apply false
    id("org.jetbrains.kotlin.plugin.compose") version "2.4.21" apply false
    id("com.chaquo.python") version "17.2.0" apply false      // runs the shared Python code inside the app
}
