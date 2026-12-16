package com.openexplee.app

import android.net.Uri
import java.net.InetAddress
import java.util.Locale

object ResearchUrlPolicy {
    private val BLOCKED_LINKEDIN_HOSTS = setOf("linkedin.com", "lnkd.in")
    private val BLOCKED_HOSTNAMES = setOf("localhost", "localhost.localdomain", "ip6-localhost", "ip6-loopback")

    fun isLinkedInHost(host: String): Boolean {
        val h = host.trim().trimEnd('.').lowercase(Locale.US)
        return BLOCKED_LINKEDIN_HOSTS.any { domain ->
            h == domain || h.endsWith(".$domain")
        }
    }

    fun validateCompanyUrl(rawUrl: String): String {
        val trimmed = rawUrl.trim()
        if (trimmed.isEmpty()) {
            throw IllegalArgumentException("Company website URL is required.")
        }
        val uri = Uri.parse(trimmed)
        val scheme = uri.scheme?.lowercase(Locale.US) ?: ""
        if (scheme != "http" && scheme != "https") {
            throw IllegalArgumentException("Only http and https company website URLs are allowed.")
        }
        if (!uri.userInfo.isNullOrEmpty()) {
            throw IllegalArgumentException("URLs with embedded credentials are not allowed.")
        }
        val host = uri.host?.trim()?.trimEnd('.')?.lowercase(Locale.US) ?: ""
        if (host.isEmpty()) {
            throw IllegalArgumentException("Website URL must include a valid domain name.")
        }
        if (isLinkedInHost(host)) {
            throw IllegalArgumentException(
                "LinkedIn URLs are blocked from automated scraping; open LinkedIn profiles externally."
            )
        }
        if (host in BLOCKED_HOSTNAMES || host.endsWith(".local") || host.endsWith(".internal")) {
            throw IllegalArgumentException("Local and internal network hosts are blocked by Research Lab policy.")
        }
        if (isPrivateOrLoopbackLiteral(host)) {
            throw IllegalArgumentException("Private or loopback IP targets are blocked by Research Lab policy.")
        }
        return uri.buildUpon().fragment(null).build().toString()
    }

    private fun isPrivateOrLoopbackLiteral(host: String): Boolean {
        val stripped = host.removePrefix("[").removeSuffix("]")
        val looksLikeIp = stripped.contains(":") || stripped.all { it.isDigit() || it == '.' }
        if (!looksLikeIp) return false
        return try {
            val addr = InetAddress.getByName(stripped)
            addr.isAnyLocalAddress ||
                addr.isLoopbackAddress ||
                addr.isLinkLocalAddress ||
                addr.isSiteLocalAddress ||
                addr.isMulticastAddress
        } catch (_: Exception) {
            true
        }
    }
}
