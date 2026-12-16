package com.openexplee.app

import android.annotation.SuppressLint
import android.content.Intent
import android.graphics.Color
import android.net.Uri
import android.net.http.SslError
import android.os.Bundle
import android.view.Gravity
import android.view.View
import android.view.ViewGroup
import android.webkit.CookieManager
import android.webkit.SslErrorHandler
import android.webkit.WebChromeClient
import android.webkit.WebResourceRequest
import android.webkit.WebSettings
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.ProgressBar
import android.widget.TextView
import androidx.activity.OnBackPressedCallback
import androidx.appcompat.app.AppCompatActivity
import com.chaquo.python.Kwarg
import com.chaquo.python.Python
import com.chaquo.python.android.AndroidPlatform
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.io.File
import java.net.HttpURLConnection
import java.net.URL

class MainActivity : AppCompatActivity() {
    companion object {
        private const val LOCAL_PORT = 8000
        private const val LOCAL_BASE_URL = "http://127.0.0.1:$LOCAL_PORT"
    }

    private val activityScope = CoroutineScope(Dispatchers.Main + SupervisorJob())
    private lateinit var webView: WebView
    private lateinit var loadingContainer: LinearLayout
    private lateinit var statusLabel: TextView
    private var pageRenderer: AndroidPageRenderer? = null

    @SuppressLint("SetJavaScriptEnabled")
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)

        val root = FrameLayout(this).apply {
            setBackgroundColor(Color.parseColor("#020617"))
        }

        webView = WebView(this).apply {
            visibility = View.INVISIBLE
            setBackgroundColor(Color.parseColor("#020617"))
            settings.apply {
                javaScriptEnabled = true
                domStorageEnabled = true
                databaseEnabled = true
                allowFileAccess = false
                allowContentAccess = false
                mixedContentMode = WebSettings.MIXED_CONTENT_NEVER_ALLOW
                useWideViewPort = true
                loadWithOverviewMode = true
            }
        }

        CookieManager.getInstance().apply {
            setAcceptCookie(true)
            setAcceptThirdPartyCookies(webView, true)
        }

        webView.webChromeClient = WebChromeClient()
        webView.webViewClient = object : WebViewClient() {
            override fun shouldOverrideUrlLoading(
                view: WebView?,
                request: WebResourceRequest?
            ): Boolean {
                val uri = request?.url ?: return false
                val host = uri.host?.lowercase()
                val scheme = uri.scheme?.lowercase()
                val port = uri.port
                val isLocalOrigin = (host == "127.0.0.1" || host == "localhost") &&
                    scheme == "http" &&
                    (port == LOCAL_PORT || port == -1)

                if (isLocalOrigin) {
                    return false
                }

                if (scheme == "http" || scheme == "https") {
                    try {
                        startActivity(Intent(Intent.ACTION_VIEW, uri))
                    } catch (_: Exception) {
                    }
                    return true
                }
                return true
            }

            override fun onReceivedSslError(
                view: WebView?,
                handler: SslErrorHandler?,
                error: SslError?
            ) {
                handler?.cancel()
            }

            override fun onPageFinished(view: WebView?, url: String?) {
                if (url?.startsWith(LOCAL_BASE_URL) == true) {
                    loadingContainer.visibility = View.GONE
                    webView.visibility = View.VISIBLE
                }
            }
        }

        loadingContainer = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER
            setBackgroundColor(Color.parseColor("#020617"))
            setPadding(48, 48, 48, 48)
        }

        val spinner = ProgressBar(this)
        statusLabel = TextView(this).apply {
            text = "Starting OpenExplee local engine..."
            setTextColor(Color.parseColor("#E2E8F0"))
            textSize = 15f
            gravity = Gravity.CENTER
            setPadding(0, 32, 0, 0)
        }

        loadingContainer.addView(spinner)
        loadingContainer.addView(statusLabel)

        root.addView(
            webView,
            FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.MATCH_PARENT
            )
        )
        root.addView(
            loadingContainer,
            FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.MATCH_PARENT
            )
        )

        setContentView(root)

        onBackPressedDispatcher.addCallback(this, object : OnBackPressedCallback(true) {
            override fun handleOnBackPressed() {
                if (webView.canGoBack()) {
                    webView.goBack()
                } else {
                    isEnabled = false
                    onBackPressedDispatcher.onBackPressed()
                }
            }
        })

        bootEmbeddedBackend()
    }

    private fun bootEmbeddedBackend() {
        activityScope.launch {
            try {
                val renderer = AndroidPageRenderer(applicationContext)
                pageRenderer = renderer

                val ready = withContext(Dispatchers.IO) {
                    val staticDir = StaticAssetInstaller.installIfNeeded(applicationContext)
                    val dbFile = File(filesDir, "openexplee.db")

                    if (!Python.isStarted()) {
                        Python.start(AndroidPlatform(applicationContext))
                    }

                    val py = Python.getInstance()
                    val entry = py.getModule("android_entry")
                    entry.callAttr(
                        "start_embedded_server",
                        dbFile.absolutePath,
                        staticDir.absolutePath,
                        Kwarg("port", LOCAL_PORT),
                        Kwarg("page_renderer", renderer)
                    )

                    waitForHealthEndpoint("$LOCAL_BASE_URL/health", maxAttempts = 60)
                }

                if (ready) {
                    webView.loadUrl("$LOCAL_BASE_URL/")
                } else {
                    statusLabel.text = "Local backend failed to respond on 127.0.0.1:$LOCAL_PORT."
                }
            } catch (exc: Exception) {
                statusLabel.text = "Failed to start OpenExplee: ${exc.message ?: exc.javaClass.simpleName}"
            }
        }
    }

    private suspend fun waitForHealthEndpoint(urlString: String, maxAttempts: Int): Boolean {
        repeat(maxAttempts) {
            try {
                val conn = (URL(urlString).openConnection() as HttpURLConnection).apply {
                    connectTimeout = 500
                    readTimeout = 500
                    requestMethod = "GET"
                }
                val code = conn.responseCode
                conn.disconnect()
                if (code in 200..299) {
                    return true
                }
            } catch (_: Exception) {
            }
            delay(250)
        }
        return false
    }

    override fun onDestroy() {
        activityScope.cancel()
        pageRenderer?.destroy()
        webView.destroy()
        if (isFinishing && Python.isStarted()) {
            try {
                Python.getInstance().getModule("android_entry").callAttr("stop_embedded_server", 2.0)
            } catch (_: Exception) {
            }
        }
        super.onDestroy()
    }
}
