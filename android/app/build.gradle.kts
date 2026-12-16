plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
    id("com.chaquo.python")
}

val stageOpenExpleeBackend by tasks.registering(Sync::class) {
    into(layout.projectDirectory.dir("src/main/python"))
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

val stageOpenExpleeStatic by tasks.registering(Sync::class) {
    into(layout.projectDirectory.dir("src/main/assets/openexplee_static"))
    from("../../app/static")
}

android {
    namespace = "com.openexplee.app"
    compileSdk = 35

    defaultConfig {
        applicationId = "com.openexplee.app"
        minSdk = 26
        targetSdk = 35
        versionCode = 1
        versionName = "1.0.0"

        ndk {
            abiFilters += listOf("arm64-v8a", "armeabi-v7a", "x86_64")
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
}

tasks.named("preBuild") {
    dependsOn(stageOpenExpleeBackend, stageOpenExpleeStatic)
}

tasks.matching {
    (it.name.startsWith("merge") || it.name.startsWith("generate") || it.name.startsWith("extract")) &&
        it.name.contains("Python", ignoreCase = true)
}.configureEach {
    dependsOn(stageOpenExpleeBackend)
}

tasks.matching {
    (it.name.startsWith("merge") || it.name.startsWith("generate")) &&
        it.name.contains("Assets", ignoreCase = true)
}.configureEach {
    dependsOn(stageOpenExpleeStatic)
}

dependencies {
    implementation("androidx.core:core-ktx:1.13.1")
    implementation("androidx.appcompat:appcompat:1.7.0")
    implementation("androidx.activity:activity-ktx:1.9.3")
    implementation("androidx.webkit:webkit:1.12.1")
    implementation("org.jetbrains.kotlinx:kotlinx-coroutines-android:1.8.1")
}
