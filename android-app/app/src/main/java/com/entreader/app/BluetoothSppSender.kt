package com.entreader.app

import android.annotation.SuppressLint
import android.bluetooth.BluetoothAdapter
import android.bluetooth.BluetoothDevice
import android.bluetooth.BluetoothManager
import android.bluetooth.BluetoothSocket
import android.content.Context
import org.json.JSONArray
import org.json.JSONObject
import java.util.UUID

@SuppressLint("MissingPermission")
class BluetoothSppSender(context: Context) {

    private val adapter: BluetoothAdapter? =
        (context.getSystemService(Context.BLUETOOTH_SERVICE) as? BluetoothManager)?.adapter

    private var socket: BluetoothSocket? = null
    private var connectedAddress: String? = null

    fun getPairedDevices(): List<BluetoothDevice> {
        return try {
            adapter?.bondedDevices?.toList().orEmpty()
        } catch (_: Exception) {
            emptyList()
        }
    }

    fun isAvailable(): Boolean = adapter != null && adapter.isEnabled

    fun sendRawUid(
        device: BluetoothDevice,
        uidHex: String,
        techs: List<String>
    ): SendResult {
        val payload = JSONObject().apply {
            put("uid_hex", uidHex)
            put("techs", JSONArray(techs))
            put("source", "bluetooth")
        }.toString() + "\n"

        return try {
            val s = ensureConnected(device)
            s.outputStream.write(payload.toByteArray(Charsets.UTF_8))
            s.outputStream.flush()
            SendResult(true, "Передано на ПК (BT): $uidHex")
        } catch (e: Exception) {
            close()
            SendResult(false, "Ошибка Bluetooth SPP: ${e.message}")
        }
    }

    private fun ensureConnected(device: BluetoothDevice): BluetoothSocket {
        val existing = socket
        if (existing != null && existing.isConnected && connectedAddress == device.address) {
            return existing
        }
        close()
        adapter?.cancelDiscovery()
        val s = device.createRfcommSocketToServiceRecord(SPP_UUID)
        s.connect()
        socket = s
        connectedAddress = device.address
        return s
    }

    fun close() {
        try {
            socket?.close()
        } catch (_: Exception) {
        }
        socket = null
        connectedAddress = null
    }

    companion object {
        // Standard Bluetooth Serial Port Profile (SPP) UUID
        private val SPP_UUID: UUID = UUID.fromString("00001101-0000-1000-8000-00805F9B34FB")
    }
}
