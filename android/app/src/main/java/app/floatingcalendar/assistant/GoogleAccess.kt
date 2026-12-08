package app.floatingcalendar.assistant

import android.accounts.Account
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import com.google.android.gms.auth.api.identity.AuthorizationRequest
import com.google.android.gms.auth.api.identity.AuthorizationResult
import com.google.android.gms.auth.api.identity.ClearTokenRequest
import com.google.android.gms.auth.api.identity.Identity
import com.google.android.gms.auth.api.identity.RevokeAccessRequest
import com.google.android.gms.common.api.Scope
import com.google.android.gms.tasks.Task
import kotlinx.coroutines.suspendCancellableCoroutine
import kotlin.coroutines.resume
import kotlin.coroutines.resumeWithException

sealed interface Access {
    data class Granted(val token: String) : Access

    /** The user has to choose an account and agree first: show [screen], pass its result to [GoogleAccess.read]. */
    data class AskUser(val screen: PendingIntent) : Access
}

/** Permission to use the user's Google Calendar. Replaceable, so tests do not need a Google account. */
interface GoogleAccess {
    /** Never shows anything. Throws if Google Play services cannot answer. */
    suspend fun request(): Access

    /** The result of the [Access.AskUser] screen. Throws if the user did not agree to everything. */
    fun read(result: Intent?): Access.Granted

    /** Forget a token Google rejected, so that the next [request] gets a new one. */
    suspend fun discard(token: String)

    /** Sign out: give the permission for [email] back. */
    suspend fun revoke(email: String)

    companion object {
        var create: (Context) -> GoogleAccess = ::PlayServicesAccess
    }
}

class NotAllPermissions : Exception()

/**
 * Google's own sign-in on Android. The app contains no key or secret: Google recognizes it by its package name and
 * signing certificate (docs/ANDROID_GOOGLE_SETUP.md), and Play services keeps the tokens.
 */
private class PlayServicesAccess(context: Context) : GoogleAccess {
    private val client = Identity.getAuthorizationClient(context.applicationContext)

    // The same two as GOOGLE_SCOPES in core/config.py.
    private val scopes = listOf("calendar.events", "calendar.calendarlist.readonly")
        .map { Scope("https://www.googleapis.com/auth/$it") }

    override suspend fun request(): Access {
        val result = client.authorize(AuthorizationRequest.builder().setRequestedScopes(scopes).build()).await()
        val screen = result.pendingIntent
        return if (result.hasResolution() && screen != null) Access.AskUser(screen) else granted(result)
    }

    override fun read(result: Intent?): Access.Granted = granted(client.getAuthorizationResultFromIntent(result))

    private fun granted(result: AuthorizationResult): Access.Granted {
        val token = result.accessToken
        if (token == null || !result.grantedScopes.containsAll(scopes.map { it.scopeUri })) throw NotAllPermissions()
        return Access.Granted(token)
    }

    override suspend fun discard(token: String) {
        client.clearToken(ClearTokenRequest.builder().setToken(token).build()).await()
    }

    override suspend fun revoke(email: String) {
        val request = RevokeAccessRequest.builder().setAccount(Account(email, "com.google")).setScopes(scopes).build()
        client.revokeAccess(request).await()
    }
}

private suspend fun <T> Task<T>.await(): T = suspendCancellableCoroutine { waiting ->
    addOnSuccessListener { waiting.resume(it) }
    addOnFailureListener { waiting.resumeWithException(it) }
    addOnCanceledListener { waiting.cancel() }
}
