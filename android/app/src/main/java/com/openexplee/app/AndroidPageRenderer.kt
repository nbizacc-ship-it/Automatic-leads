package com.openexplee.app

import android.annotation.SuppressLint
import android.content.Context
import android.net.http.SslError
import android.webkit.SslErrorHandler
import android.webkit.WebResourceError
import android.webkit.WebResourceRequest
import android.webkit.WebSettings
import android.webkit.WebView
import android.webkit.WebViewClient
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
import kotlinx.coroutines.withTimeoutOrNull
import org.json.JSONObject
import org.json.JSONTokener

class AndroidPageRenderer(private val appContext: Context) {
    private val renderMutex = Mutex()
    private var hiddenWebView: WebView? = null

    fun renderPageJson(rawUrl: String, timeoutMs: Int = 15000): String? = runBlocking {
        val safeUrl = try {
            ResearchUrlPolicy.validateCompanyUrl(rawUrl)
        } catch (_: Exception) {
            return@runBlocking null
        }

        renderMutex.withLock {
            val boundedTimeout = timeoutMs.coerceIn(3000, 30000).toLong()
            val pageReady = CompletableDeferred<Pair<String, String>?>()

            withContext(Dispatchers.Main) {
                val webView = ensureWebView()
                var latestUrl = safeUrl
                var failed = false

                webView.webViewClient = object : WebViewClient() {
                    override fun shouldOverrideUrlLoading(
                        view: WebView?,
                        request: WebResourceRequest?
                    ): Boolean {
                        val target = request?.url?.toString() ?: return true
                        return try {
                            latestUrl = ResearchUrlPolicy.validateCompanyUrl(target)
                            false
                        } catch (_: Exception) {
                            failed = true
                            view?.stopLoading()
                            pageReady.complete(null)
                            true
                        }
                    }

                    override fun onReceivedSslError(
                        view: WebView?,
                        handler: SslErrorHandler?,
                        error: SslError?
                    ) {
                        handler?.cancel()
                        failed = true
                        pageReady.complete(null)
                    }

                    override fun onReceivedError(
                        view: WebView?,
                        request: WebResourceRequest?,
                        error: WebResourceError?
                    ) {
                        if (request?.isForMainFrame == true) {
                            failed = true
                            pageReady.complete(null)
                        }
                    }

                    override fun onPageFinished(view: WebView?, url: String?) {
                        if (failed || pageReady.isCompleted) return
                        val finishedUrl = try {
                            ResearchUrlPolicy.validateCompanyUrl(url ?: latestUrl)
                        } catch (_: Exception) {
                            pageReady.complete(null)
                            return
                        }
                        view?.evaluateJavascript("document.documentElement.outerHTML") { rawJson ->
                            val html = decodeEvaluateJsString(rawJson)
                            if (html.isNullOrBlank()) {
                                pageReady.complete(null)
                            } else {
                                pageReady.complete(finishedUrl to html)
                            }
                        } ?: pageReady.complete(null)
                    }
                }

                webView.loadUrl(safeUrl)
            }

            val result = withTimeoutOrNull(boundedTimeout) {
                pageReady.await()
            }

            withContext(Dispatchers.Main) {
                hiddenWebView?.stopLoading()
            }

            if (result == null) {
                null
            } else {
                JSONObject()
                    .put("final_url", result.first)
                    .put("html", result.second)
                    .toString()
            }
        }
    }

    fun destroy() {
        hiddenWebView?.apply {
            stopLoading()
            destroy()
        }
        hiddenWebView = null
    }

    @SuppressLint("SetJavaScriptEnabled")
    private fun ensureWebView(): WebView {
        hiddenWebView?.let { return it }
        val wv = WebView(appContext)
        wv.settings.apply {
            javaScriptEnabled = true
            domStorageEnabled = true
            allowFileAccess = false
            allowContentAccess = false
            mixedContentMode = WebSettings.MIXED_CONTENT_NEVER_ALLOW
            loadsImagesAutomatically = false
            blockNetworkImage = true
        }
        hiddenWebView = wv
        return wv
    }

    private fun decodeEvaluateJsString(raw: String?): String? {
        if (raw.isNullOrBlank() || raw == "null") return null
        return try {
            JSONTokener(raw).nextValue() as? String
        } catch (_: Exception) {
            null
        }
    }
}
