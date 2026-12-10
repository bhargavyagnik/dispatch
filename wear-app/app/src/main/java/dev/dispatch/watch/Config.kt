package dev.dispatch.watch

object Config {
    val url = BuildConfig.SUPABASE_URL.trimEnd('/')
    const val anon = BuildConfig.ANON_KEY
    const val device = BuildConfig.DEVICE_KEY
    val ready = url.startsWith("https://") && anon.isNotBlank() && device.isNotBlank()
}
