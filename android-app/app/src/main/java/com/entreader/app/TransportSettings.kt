package com.entreader.app

import android.content.Context

enum class TransportMode(val key: String) {
    WIFI("wifi"),
    USB("usb"),
    BLUETOOTH("bluetooth")
}

data class ReaderSettings(
    val transport: TransportMode = TransportMode.WIFI,
    val host: String = "192.168.1.10",
    val port: Int = 8765,
    val feedbackEnabled: Boolean = true,
    val lastBtAddress: String = ""
)

class TransportSettings(context: Context) {
    private val prefs = context.getSharedPreferences("ent_reader_prefs", Context.MODE_PRIVATE)

    fun load(): ReaderSettings {
        val transportKey = prefs.getString("transport", TransportMode.WIFI.key)
        val transport = TransportMode.values().firstOrNull { it.key == transportKey }
            ?: TransportMode.WIFI

        return ReaderSettings(
            transport = transport,
            host = prefs.getString("host", "192.168.1.10") ?: "192.168.1.10",
            port = prefs.getInt("port", 8765),
            feedbackEnabled = prefs.getBoolean("feedback", true),
            lastBtAddress = prefs.getString("bt_address", "") ?: ""
        )
    }

    fun save(settings: ReaderSettings) {
        prefs.edit()
            .putString("transport", settings.transport.key)
            .putString("host", settings.host.trim())
            .putInt("port", settings.port)
            .putBoolean("feedback", settings.feedbackEnabled)
            .putString("bt_address", settings.lastBtAddress)
            .apply()
    }
}
