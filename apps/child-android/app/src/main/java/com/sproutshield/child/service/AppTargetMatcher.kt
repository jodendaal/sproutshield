package com.sproutshield.child.service

/**
 * Pure-Kotlin cross-platform app target matcher and critical Android package guard.
 */
object AppTargetMatcher {

    private val aliasPackages: Map<String, Set<String>> = mapOf(
        "youtube" to setOf("com.google.android.youtube", "com.google.android.apps.youtube.kids"),
        "tiktok" to setOf("com.zhiliaoapp.musically", "com.ss.android.ugc.trill"),
        "roblox" to setOf("com.roblox.client"),
        "discord" to setOf("com.discord"),
        "instagram" to setOf("com.instagram.android"),
        "snapchat" to setOf("com.snapchat.android"),
        "whatsapp" to setOf("com.whatsapp", "com.whatsapp.w4b"),
        "telegram" to setOf("org.telegram.messenger", "org.thunderdog.challegram"),
        "netflix" to setOf("com.netflix.mediaclient"),
        "twitch" to setOf("tv.twitch.android.app"),
        "minecraft" to setOf("com.mojang.minecraftpe"),
        "fortnite" to setOf("com.epicgames.fortnite"),
        "chrome" to setOf("com.android.chrome"),
        "firefox" to setOf("org.mozilla.firefox"),
        "msedge" to setOf("com.microsoft.emmx"),
        "reddit" to setOf("com.reddit.frontpage"),
        "spotify" to setOf("com.spotify.music"),
        "facebook" to setOf("com.facebook.katana"),
        "messenger" to setOf("com.facebook.orca")
    )

    private val staticExemptPackages: Set<String> = setOf(
        "android",
        "com.android.systemui",
        "com.android.dialer",
        "com.google.android.dialer",
        "com.samsung.android.dialer",
        "com.android.phone",
        "com.android.server.telecom",
        "com.android.incallui",
        "com.samsung.android.incallui",
        "com.android.emergency",
        "com.android.contacts",
        "com.google.android.contacts",
        "com.samsung.android.app.contacts",
        "com.android.settings",
        "com.google.android.permissioncontroller",
        "com.android.permissioncontroller",
        "com.google.android.packageinstaller",
        "com.android.packageinstaller",
        "com.google.android.inputmethod.latin",
        "com.samsung.android.honeyboard",
        "com.coloros.smartsidebar",
        "com.oplus.smartsidebar",
        "com.samsung.android.app.cocktailbarservice"
    )

    fun isAlwaysExemptPackage(
        packageName: String,
        selfPackageName: String,
        dynamicExemptPackages: Set<String> = emptySet()
    ): Boolean {
        val lower = packageName.trim().lowercase()
        if (lower.isEmpty()) return true
        if (lower == selfPackageName.lowercase()) return true
        if (lower in staticExemptPackages) return true
        if (dynamicExemptPackages.any { it.equals(lower, ignoreCase = true) }) return true
        if ("launcher" in lower ||
            "inputmethod" in lower ||
            "keyboard" in lower ||
            "permissioncontroller" in lower ||
            "smartsidebar" in lower ||
            "cocktailbar" in lower ||
            "systemui" in lower
        ) {
            return true
        }
        return false
    }

    fun matches(target: String, packageName: String): Boolean {
        val normTarget = target.trim().lowercase().removeSuffix(".exe")
        val normPkg = packageName.trim().lowercase()
        if (normTarget.isEmpty() || normPkg.isEmpty()) return false
        if (normTarget == normPkg) return true
        return aliasPackages[normTarget]?.contains(normPkg) == true
    }
}
