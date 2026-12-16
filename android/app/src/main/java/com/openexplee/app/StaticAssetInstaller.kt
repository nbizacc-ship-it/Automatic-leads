package com.openexplee.app

import android.content.Context
import android.content.res.AssetManager
import androidx.core.content.pm.PackageInfoCompat
import java.io.File
import java.io.IOException

object StaticAssetInstaller {
    private const val ASSET_ROOT = "openexplee_static"
    private const val VERSION_MARKER = ".openexplee_asset_version"

    fun installIfNeeded(context: Context): File {
        val targetDir = File(context.filesDir, ASSET_ROOT)
        val versionCode = try {
            val pkgInfo = context.packageManager.getPackageInfo(context.packageName, 0)
            PackageInfoCompat.getLongVersionCode(pkgInfo).toString()
        } catch (_: Exception) {
            "1"
        }

        val markerFile = File(targetDir, VERSION_MARKER)
        val indexFile = File(targetDir, "index.html")
        if (markerFile.isFile && indexFile.isFile && markerFile.readText().trim() == versionCode) {
            return targetDir
        }

        targetDir.mkdirs()
        copyAssetDir(context.assets, ASSET_ROOT, targetDir)
        markerFile.writeText(versionCode)
        return targetDir
    }

    private fun copyAssetDir(assets: AssetManager, assetPath: String, destDir: File) {
        val children = try {
            assets.list(assetPath) ?: emptyArray()
        } catch (_: IOException) {
            emptyArray()
        }
        if (children.isEmpty()) {
            copyAssetFile(assets, assetPath, destDir)
            return
        }
        destDir.mkdirs()
        for (child in children) {
            val childAssetPath = "$assetPath/$child"
            val childDest = File(destDir, child)
            val subChildren = try {
                assets.list(childAssetPath) ?: emptyArray()
            } catch (_: IOException) {
                emptyArray()
            }
            if (subChildren.isEmpty()) {
                copyAssetFile(assets, childAssetPath, childDest)
            } else {
                copyAssetDir(assets, childAssetPath, childDest)
            }
        }
    }

    private fun copyAssetFile(assets: AssetManager, assetPath: String, destFile: File) {
        destFile.parentFile?.mkdirs()
        assets.open(assetPath).use { input ->
            destFile.outputStream().use { output ->
                input.copyTo(output)
            }
        }
    }
}
