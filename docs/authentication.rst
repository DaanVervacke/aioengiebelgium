Authentication
==============

The login is a stateful two-step flow. ``async_start_authentication`` runs
the credentials phase and returns an :class:`~aioengiebelgium.AuthFlow`
object that awaits your MFA code. Call ``async_submit_mfa`` on that flow
once you receive the code.

.. code-block:: python

   from aioengiebelgium import EngieBeClient, MfaMethod


   async def login(client: EngieBeClient) -> None:
       async with await client.async_start_authentication(
           "user@example.com",
           "password",
           mfa_method=MfaMethod.SMS,
       ) as flow:
           # Once you receive your MFA code, then:
           await flow.async_submit_mfa("123456")

``MfaMethod`` selects the second-factor channel. The known values are
``SMS`` and ``EMAIL``. ENGIE also sends an SMS code during an email login,
because the login page starts on SMS. Submit the code from the email.

A failed code raises
:class:`~aioengiebelgium.EngieBeMfaError`. The flow stays open after that
error, so you can call ``async_submit_mfa`` again with a new code. Any
other error closes the login session if the flow created it. After a
finished login, such an error, an abort or a client close, a further
``async_submit_mfa``
raises :class:`~aioengiebelgium.EngieBeAuthenticationError`. Call
``async_abort`` to give up. It closes the login session if the flow created
it. Use the flow as ``async with flow:`` to call ``async_abort`` when the
block exits, including on cancellation. Bad credentials or an expired token raise
:class:`~aioengiebelgium.EngieBeAuthenticationError`. A captcha on any page of
the login flow, including the MFA challenge, raises
:class:`~aioengiebelgium.EngieBeCaptchaRequiredError`: ENGIE
flags the connecting IP address, so retry the login from another network.
A page or response the
flow cannot follow raises
:class:`~aioengiebelgium.EngieBeAuthFlowError`, a communication error: the
failure is server-side or transient, so retry the flow instead of asking
for credentials again.

``async_submit_mfa`` returns the new ``(access_token, refresh_token)`` pair
and also passes it to ``on_token_refresh``.

Token rotation
--------------

ENGIE rotates the refresh token on every refresh call, and the previous
refresh token becomes invalid immediately. If you pass an
``on_token_refresh`` callback, it receives the new
``(access_token, refresh_token)`` pair whenever the tokens change. That
happens after a completed login, on a manual refresh, on an automatic
refresh before expiry, and on a refresh triggered by a 401.

You must persist every rotated pair durably. If you keep using the old
refresh token after a rotation, the next refresh fails and the user has to
log in again.

Every authenticated request waits while the callback runs, so a new pair is
persisted before a request uses it. Keep the callback fast and never
blocking: a slow storage write stalls those requests. Requests the callback
makes itself do not wait. The callback must not wait for a lock or task that
is itself waiting on a client request, because neither would ever finish.

The refresh and the deliveries to the callback run in their own tasks, so
cancelling a request does not stop them. Deliveries are ordered. A pair superseded before delivery
is dropped, so the callback always ends on the newest pair. Closing the
client waits for a refresh or a delivery in flight and delivers a rotation recorded just
before the close, so a queued pair is never dropped by a close. A callback
that closes the client must await ``close()``: a close it leaves running in
another task does not wait for that callback. Token work
started after the close raises
:class:`~aioengiebelgium.EngieBeClientClosedError`.

The client logs an exception raised by the callback and continues. It does
not re-raise it, so handle and report storage failures inside the callback.

Reusing saved tokens
--------------------

Pass a stored token pair to the constructor to skip the login entirely:

.. code-block:: python

   from aioengiebelgium import EngieBeClient


   async def resume(access: str, refresh: str) -> None:
       async with EngieBeClient(
           access_token=access,
           refresh_token=refresh,
           on_token_refresh=persist_tokens,
       ) as client:
           relations = await client.async_get_customer_account_relations()

``persist_tokens`` is the callback from :doc:`quickstart`. A refresh token
on its own also skips the login: the first authenticated request refreshes
the pair. The EPEX endpoint omits that proactive refresh.

On a 401 the client refreshes and retries once. An optional-auth endpoint
like EPEX only reaches that refresh when the token it sent was rejected:
without a held token it sends no ``Authorization`` header, and a 401 then
raises :class:`~aioengiebelgium.EngieBeAuthenticationError` with no retry.
A rejected held token with no refresh token retries once with no header,
and a 401 on that retry raises the same error.

Refreshes are serialized behind a lock. A request that waits on a refresh
already in progress reuses its new tokens instead of starting another one.
A 401 for a token that was replaced in the meantime retries with the new
token. After a failed refresh, each waiting request tries its own refresh.

Token state
-----------

The access token is a JWT. ``access_token_expiry`` reads its ``exp`` claim,
and ``is_access_token_expired(now)`` takes a caller-supplied aware ``now``.
A naive ``now`` raises
:class:`~aioengiebelgium.EngieBeInvalidArgumentsError`.
The JWT ``sub`` claim, exposed as ``subject``, is the stable account
identifier. Do not substitute the user's email for it.

Session ownership
-----------------

An injected ``session`` is caller-owned. The client closes only a session
it created itself, so a caller that injects a session keeps responsibility
for closing it. A login does not use that session, because it needs its own
cookies. It opens one for each login, or uses the ``auth_session`` you pass to
``async_start_authentication``, which you close yourself.

Close the client with ``await client.close()`` or use it as
``async with``. A close aborts any login the client started that has not
finished. A code submission already running on your own ``auth_session``
still finishes, but its tokens are discarded. The close waits for token work
in flight or queued, then refuses new token work. A callback in progress can
still make requests until it returns, unless it closed the client itself.
Cancelling ``close()`` does not stop the
shutdown. A closed client raises
:class:`~aioengiebelgium.EngieBeClientClosedError`.
