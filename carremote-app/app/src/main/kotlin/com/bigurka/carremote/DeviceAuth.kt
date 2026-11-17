package com.bigurka.carremote

import android.app.Activity
import android.app.KeyguardManager
import android.content.Context
import android.hardware.biometrics.BiometricManager
import android.hardware.biometrics.BiometricPrompt
import android.os.Build
import android.os.CancellationSignal

/** Impronta, volto o PIN/schema del telefono, con la finestra di sicurezza di Android. */
object DeviceAuth {
    private const val AUTHENTICATORS =
        BiometricManager.Authenticators.BIOMETRIC_WEAK or
            BiometricManager.Authenticators.DEVICE_CREDENTIAL

    /** True se il dispositivo ha almeno un blocco schermo o un sensore biometrico configurato. */
    fun available(context: Context): Boolean {
        if (Build.VERSION.SDK_INT >= 30) {
            val manager = context.getSystemService(BiometricManager::class.java) ?: return false
            return manager.canAuthenticate(AUTHENTICATORS) == BiometricManager.BIOMETRIC_SUCCESS
        }
        if (Build.VERSION.SDK_INT >= 29) {
            val keyguard = context.getSystemService(KeyguardManager::class.java)
            return keyguard?.isDeviceSecure == true
        }
        return false // Android 9: niente PIN del telefono nella finestra, si usa il secondo tap
    }

    @Suppress("DEPRECATION")
    fun authenticate(
        activity: Activity,
        title: String,
        onSuccess: () -> Unit,
        onFailure: (String) -> Unit,
    ) {
        val builder = BiometricPrompt.Builder(activity)
            .setTitle(title)
            .setSubtitle("Conferma per inviare il comando")
        if (Build.VERSION.SDK_INT >= 30) {
            builder.setAllowedAuthenticators(AUTHENTICATORS)
        } else {
            builder.setDeviceCredentialAllowed(true)
        }
        builder.build().authenticate(
            CancellationSignal(),
            activity.mainExecutor,
            object : BiometricPrompt.AuthenticationCallback() {
                override fun onAuthenticationSucceeded(result: BiometricPrompt.AuthenticationResult?) {
                    onSuccess()
                }

                override fun onAuthenticationError(errorCode: Int, errString: CharSequence?) {
                    // Annullato dall'utente: niente messaggio.
                    if (errorCode == BiometricPrompt.BIOMETRIC_ERROR_USER_CANCELED ||
                        errorCode == BiometricPrompt.BIOMETRIC_ERROR_CANCELED
                    ) return
                    onFailure(errString?.toString() ?: "Autenticazione non riuscita")
                }
            },
        )
    }
}
