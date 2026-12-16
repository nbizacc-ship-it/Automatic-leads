plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
    id("com.chaquo.python")
}

val generatedPythonDir = layout.buildDirectory.dir("generated/openexplee/python")
val generatedAssetsDir = layout.buildDirectory.dir("generated/openexplee/assets")

val syncOpenExpleePython by tasks.registering(Sync::class) {
    into(generatedPythonDir)
    from("../../app") {
        into("app")
        exclude("static/**")
        exclude("**/__pycache__/**")
        exclude("**/*.pyc")
    }
    from("../../python") {
        include("android_entry.py")
    }
}

val syncOpenExpleeAssets by tasks.registering(Sync::class) {
    into(generatedAssetsDir.map { it.dir("openexplee_static") })
    from("../../app/static")
}

android {
    namespace = "com.openexplee.app"
    compileSdk = 34

    defaultConfig {
        applicationId = "com.openexplee.app"
        minSdk = 26
        targetSdk = 34
        versionCode = 1
        versionName = "1.0.0"

        ndk {
            abiFilters += listOf("arm64-v8a", "armeabi-v7a", "x86_64")
        }
    }

    sourceSets {
        getByName("main") {
            assets.srcDir(generatedAssetsDir)
        }
    }

    buildTypes {
        release {
            isMinifyEnabled = false
            proguardFiles(
                getDefaultProguardFile("proguard-android-optimize.txt"),
                "proguard-rules.pro"
            )
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    kotlinOptions {
        jvmTarget = "17"
    }
}

chaquopy {
    defaultConfig {
        version = "3.11"
        pip {
            install("-r", file("../../app-requirements-android.txt").absolutePath)
        }
    }
    sourceSets {
        getByName("main") {
            srcDir(generatedPythonDir)
        }
    }
}

tasks.named("preBuild") {
    dependsOn(syncOpenExpleePython, syncOpenExpleeAssets)
}

tasks.matching {
    it.name.contains("Python", ignoreCase = true)
}.configureEach {
    dependsOn(syncOpenExpleePython)
}

tasks.matching {
    it.name.contains("Assets", ignoreCase = true)
}.configureEach {
    dependsOn(syncOpenExpleeAssets)
}

dependencies {
    implementation("androidx.core:core-ktx:1.13.1")
    implementation("androidx.appcompat:appcompat:1.7.0")
    implementation("androidx.activity:activity-ktx:1.9.3")
    implementation("androidx.webkit:webkit:1.12.1")
    implementation("org.jetbrains.kotlinx:kotlinx-coroutines-android:1.8.1")
}
