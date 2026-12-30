package com.entreader.app

import android.Manifest
import android.annotation.SuppressLint
import android.bluetooth.BluetoothDevice
import android.content.Context
import android.content.pm.PackageManager
import android.media.AudioManager
import android.media.ToneGenerator
import android.nfc.NfcAdapter
import android.nfc.Tag
import android.os.Build
import android.os.Bundle
import android.os.SystemClock
import android.os.VibrationEffect
import android.os.Vibrator
import android.os.VibratorManager
import android.view.View
import android.widget.ArrayAdapter
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AppCompatActivity
import androidx.core.content.ContextCompat
import com.entreader.app.databinding.ActivityMainBinding
import java.util.concurrent.Executors

class MainActivity : AppCompatActivity(), NfcAdapter.ReaderCallback {

    private lateinit var binding: ActivityMainBinding
    private lateinit var store: TransportSettings
    private lateinit var btSender: BluetoothSppSender

    private var nfcAdapter: NfcAdapter? = null
    private val ioExecutor = Executors.newSingleThreadExecutor()
    private var pairedDevices: List<BluetoothDevice> = emptyList()

    private var lastUidHex: String = ""
    private var lastScanTimeMs: Long = 0L

    private val btPermissionLauncher = registerForActivityResult(
        ActivityResultContracts.RequestMultiplePermissions()
    ) { grants ->
        if (grants.values.all { it }) {
            refreshPairedDevices()
        } else {
            updateBtStatus("Нужно разрешение Bluetooth", false)
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        binding = ActivityMainBinding.inflate(layoutInflater)
        setContentView(binding.root)

        store = TransportSettings(this)
        nfcAdapter = NfcAdapter.getDefaultAdapter(this)
        btSender = BluetoothSppSender(this)

        loadUiFromSettings(store.load())
        setupListeners()
        checkNfcState()
    }

    override fun onResume() {
        super.onResume()
        enableNfcReader()
    }

    override fun onPause() {
        super.onPause()
        disableNfcReader()
        store.save(collectSettings())
    }

    override fun onDestroy() {
        super.onDestroy()
        btSender.close()
        ioExecutor.shutdown()
    }

    private fun loadUiFromSettings(s: ReaderSettings) {
        when (s.transport) {
            TransportMode.WIFI -> binding.rbWifi.isChecked = true
            TransportMode.USB -> binding.rbUsb.isChecked = true
            TransportMode.BLUETOOTH -> binding.rbBluetooth.isChecked = true
        }
        binding.etHost.setText(s.host)
        binding.etPort.setText(s.port.toString())
        binding.cbBeepVibrate.isChecked = s.feedbackEnabled
        updateTransportVisibility(s.transport)
        if (s.transport == TransportMode.BLUETOOTH) {
            ensureBluetoothReady()
        }
    }

    private fun collectSettings(): ReaderSettings {
        val transport = when {
            binding.rbUsb.isChecked -> TransportMode.USB
            binding.rbBluetooth.isChecked -> TransportMode.BLUETOOTH
            else -> TransportMode.WIFI
        }
        val port = binding.etPort.text?.toString()?.toIntOrNull()?.coerceIn(1, 65535) ?: 8765
        val selectedBt = pairedDevices.getOrNull(binding.spBtDevices.selectedItemPosition)?.address.orEmpty()

        return ReaderSettings(
            transport = transport,
            host = binding.etHost.text?.toString()?.trim().orEmpty().ifEmpty { "192.168.1.10" },
            port = port,
            feedbackEnabled = binding.cbBeepVibrate.isChecked,
            lastBtAddress = selectedBt
        )
    }

    private fun setupListeners() {
        binding.rgTransport.setOnCheckedChangeListener { _, _ ->
            val settings = collectSettings()
            updateTransportVisibility(settings.transport)
            store.save(settings)
            if (settings.transport == TransportMode.BLUETOOTH) {
                ensureBluetoothReady()
            }
        }

        binding.btnPing.setOnClickListener {
            val s = collectSettings()
            store.save(s)
            val targetHost = if (s.transport == TransportMode.USB) "127.0.0.1" else s.host
            updateSendStatus("Проверка связи с $targetHost:${s.port}...", true)
            ioExecutor.execute {
                val res = NetworkSender.ping(targetHost, s.port)
                runOnUiThread { updateSendStatus(res.message, res.ok) }
            }
        }

        binding.btnSendTest.setOnClickListener {
            sendRaw("1A2B3C4D", listOf("Test"))
        }
    }

    private fun updateTransportVisibility(mode: TransportMode) {
        binding.layoutWifiSettings.visibility = if (mode == TransportMode.WIFI) View.VISIBLE else View.GONE
        binding.tvUsbHint.visibility = if (mode == TransportMode.USB) View.VISIBLE else View.GONE
        binding.layoutBtSettings.visibility = if (mode == TransportMode.BLUETOOTH) View.VISIBLE else View.GONE
        binding.btnPing.visibility = if (mode == TransportMode.BLUETOOTH) View.GONE else View.VISIBLE
    }

    private fun checkNfcState() {
        val adapter = nfcAdapter
        when {
            adapter == null -> {
                binding.tvNfcStatus.text = "NFC отсутствует на этом устройстве"
                binding.tvNfcStatus.setTextColor(getColor(R.color.status_err))
            }
            !adapter.isEnabled -> {
                binding.tvNfcStatus.text = "NFC выключен — включите его в настройках"
                binding.tvNfcStatus.setTextColor(getColor(R.color.status_warn))
            }
            else -> {
                binding.tvNfcStatus.text = getString(R.string.tap_card_hint)
                binding.tvNfcStatus.setTextColor(getColor(R.color.status_ok))
            }
        }
    }

    private fun enableNfcReader() {
        val adapter = nfcAdapter ?: return
        checkNfcState()
        if (!adapter.isEnabled) return
        val flags = NfcAdapter.FLAG_READER_NFC_A or
            NfcAdapter.FLAG_READER_NFC_B or
            NfcAdapter.FLAG_READER_NFC_F or
            NfcAdapter.FLAG_READER_NFC_V or
            NfcAdapter.FLAG_READER_NO_PLATFORM_SOUNDS
        adapter.enableReaderMode(this, this, flags, null)
    }

    private fun disableNfcReader() {
        nfcAdapter?.disableReaderMode(this)
    }

    override fun onTagDiscovered(tag: Tag) {
        val uid = tag.id ?: return
        val rawHex = uid.joinToString("") { "%02X".format(it) }
        val now = SystemClock.elapsedRealtime()
        if (rawHex == lastUidHex && now - lastScanTimeMs < 1200L) {
            return
        }
        lastUidHex = rawHex
        lastScanTimeMs = now

        val techs = tag.techList.map { it.substringAfterLast('.') }
        runOnUiThread {
            sendRaw(rawHex, techs)
        }
    }

    private fun sendRaw(rawHex: String, techs: List<String>) {
        val s = collectSettings()
        binding.tvLastRaw.text = rawHex
        if (s.feedbackEnabled) playFeedback()

        ioExecutor.execute {
            val result = when (s.transport) {
                TransportMode.WIFI -> NetworkSender.sendRawUid(
                    host = s.host,
                    port = s.port,
                    uidHex = rawHex,
                    techs = techs,
                    source = "wifi"
                )
                TransportMode.USB -> NetworkSender.sendRawUid(
                    host = "127.0.0.1",
                    port = s.port,
                    uidHex = rawHex,
                    techs = techs,
                    source = "usb"
                )
                TransportMode.BLUETOOTH -> {
                    val device = pairedDevices.getOrNull(binding.spBtDevices.selectedItemPosition)
                    if (device == null) {
                        SendResult(false, "Выберите спаренный ПК в списке Bluetooth")
                    } else {
                        btSender.sendRawUid(device, rawHex, techs)
                    }
                }
            }
            runOnUiThread { updateSendStatus(result.message, result.ok) }
        }
    }

    private fun playFeedback() {
        try {
            val vibrator = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
                (getSystemService(Context.VIBRATOR_MANAGER_SERVICE) as VibratorManager).defaultVibrator
            } else {
                @Suppress("DEPRECATION")
                getSystemService(Context.VIBRATOR_SERVICE) as Vibrator
            }
            vibrator.vibrate(VibrationEffect.createOneShot(60, VibrationEffect.DEFAULT_AMPLITUDE))
        } catch (_: Exception) {
        }
        try {
            val tone = ToneGenerator(AudioManager.STREAM_NOTIFICATION, 75)
            tone.startTone(ToneGenerator.TONE_PROP_ACK, 110)
        } catch (_: Exception) {
        }
    }

    private fun ensureBluetoothReady() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
            val needed = listOf(Manifest.permission.BLUETOOTH_CONNECT).filter {
                ContextCompat.checkSelfPermission(this, it) != PackageManager.PERMISSION_GRANTED
            }
            if (needed.isNotEmpty()) {
                btPermissionLauncher.launch(needed.toTypedArray())
                return
            }
        }
        refreshPairedDevices()
    }

    @SuppressLint("MissingPermission")
    private fun refreshPairedDevices() {
        if (!btSender.isAvailable()) {
            updateBtStatus("Включите Bluetooth на телефоне", false)
            return
        }
        pairedDevices = btSender.getPairedDevices()
        val names = if (pairedDevices.isEmpty()) {
            listOf("Нет спаренных ПК")
        } else {
            pairedDevices.map { "${it.name ?: "ПК"} (${it.address})" }
        }
        binding.spBtDevices.adapter = ArrayAdapter(
            this,
            android.R.layout.simple_spinner_dropdown_item,
            names
        )
        val savedAddr = store.load().lastBtAddress
        val idx = pairedDevices.indexOfFirst { it.address == savedAddr }
        if (idx >= 0) binding.spBtDevices.setSelection(idx)
        updateBtStatus(
            if (pairedDevices.isEmpty()) "Спарьте телефон с ПК в настройках BT" else "Выберите ПК для отправки по BT SPP",
            pairedDevices.isNotEmpty()
        )
    }

    private fun updateBtStatus(text: String, ok: Boolean) {
        binding.tvBtStatus.text = text
        binding.tvBtStatus.setTextColor(getColor(if (ok) R.color.status_ok else R.color.text_secondary))
    }

    private fun updateSendStatus(text: String, ok: Boolean) {
        binding.tvSendStatus.text = "Статус: $text"
        binding.tvSendStatus.setTextColor(getColor(if (ok) R.color.status_ok else R.color.status_err))
    }
}
