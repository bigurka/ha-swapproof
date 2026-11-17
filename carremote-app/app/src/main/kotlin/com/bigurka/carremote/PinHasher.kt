package com.bigurka.carremote

import java.security.MessageDigest
import java.security.SecureRandom

/** Il PIN dell'app non si salva mai in chiaro: si tiene solo un'impronta con un "sale" casuale. */
object PinHasher {
    fun newSalt(): String = randomHex(16)

    fun hash(pin: String, salt: String): String {
        val digest = MessageDigest.getInstance("SHA-256").digest((salt + ":" + pin).toByteArray())
        return digest.joinToString("") { "%02x".format(it) }
    }

    fun verify(pin: String, salt: String, expected: String): Boolean {
        val actual = hash(pin, salt)
        // Confronto a tempo costante.
        return MessageDigest.isEqual(actual.toByteArray(), expected.toByteArray())
    }

    /** ID casuale per un webhook: 32 byte dal generatore sicuro, 64 caratteri esadecimali. */
    fun randomHex(bytes: Int): String {
        val data = ByteArray(bytes)
        SecureRandom().nextBytes(data)
        return data.joinToString("") { "%02x".format(it) }
    }
}
