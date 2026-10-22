import type { WebAuthnJson } from "../api/client";

/**
 * Passkeys in the browser (ADR 0021). The server sends and expects JSON with binary
 * fields as base64url, the browser API wants and gives ArrayBuffers.
 */

function toBuffer(text: string): ArrayBuffer {
  const base64 = text.replace(/-/g, "+").replace(/_/g, "/").padEnd(Math.ceil(text.length / 4) * 4, "=");
  const bytes = Uint8Array.from(atob(base64), (c) => c.charCodeAt(0));
  return bytes.buffer;
}

function toText(buffer: ArrayBuffer | ArrayBufferView | null | undefined): string | null {
  if (!buffer) return null;
  const bytes =
    buffer instanceof ArrayBuffer
      ? new Uint8Array(buffer)
      : new Uint8Array(buffer.buffer, buffer.byteOffset, buffer.byteLength);
  let binary = "";
  for (const byte of bytes) binary += String.fromCharCode(byte);
  return btoa(binary).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

interface Descriptor {
  id: string;
  type: "public-key";
  transports?: AuthenticatorTransport[];
}

const descriptors = (list: unknown): PublicKeyCredentialDescriptor[] =>
  ((list as Descriptor[] | undefined) ?? []).map((d) => ({ ...d, id: toBuffer(d.id) }));

export function passkeysSupported(): boolean {
  return typeof window.PublicKeyCredential === "function" && "credentials" in navigator;
}

export function creationOptions(json: WebAuthnJson): PublicKeyCredentialCreationOptions {
  const options = json as unknown as PublicKeyCredentialCreationOptions & {
    challenge: string;
    user: { id: string; name: string; displayName: string };
    excludeCredentials?: Descriptor[];
  };
  return {
    ...options,
    challenge: toBuffer(options.challenge),
    user: { ...options.user, id: toBuffer(options.user.id) },
    excludeCredentials: descriptors(options.excludeCredentials),
  };
}

export function requestOptions(json: WebAuthnJson): PublicKeyCredentialRequestOptions {
  const options = json as unknown as PublicKeyCredentialRequestOptions & {
    challenge: string;
    allowCredentials?: Descriptor[];
  };
  return {
    ...options,
    challenge: toBuffer(options.challenge),
    allowCredentials: descriptors(options.allowCredentials),
  };
}

/** The browser's answer as the server expects it. */
export function credentialJson(credential: PublicKeyCredential): WebAuthnJson {
  const response = credential.response;
  const common = {
    id: credential.id,
    rawId: toText(credential.rawId),
    type: credential.type,
    clientExtensionResults: credential.getClientExtensionResults(),
    authenticatorAttachment: credential.authenticatorAttachment ?? null,
  };
  if ("attestationObject" in response) {
    const attestation = response as AuthenticatorAttestationResponse;
    return {
      ...common,
      response: {
        clientDataJSON: toText(attestation.clientDataJSON),
        attestationObject: toText(attestation.attestationObject),
        transports: attestation.getTransports(),
      },
    };
  }
  const assertion = response as AuthenticatorAssertionResponse;
  return {
    ...common,
    response: {
      clientDataJSON: toText(assertion.clientDataJSON),
      authenticatorData: toText(assertion.authenticatorData),
      signature: toText(assertion.signature),
      userHandle: toText(assertion.userHandle),
    },
  };
}

export async function createPasskey(options: WebAuthnJson): Promise<WebAuthnJson> {
  const credential = await navigator.credentials.create({ publicKey: creationOptions(options) });
  if (!(credential instanceof PublicKeyCredential)) throw new Error("No passkey was created.");
  return credentialJson(credential);
}

export async function answerWithPasskey(options: WebAuthnJson): Promise<WebAuthnJson> {
  const credential = await navigator.credentials.get({ publicKey: requestOptions(options) });
  if (!(credential instanceof PublicKeyCredential)) throw new Error("No passkey answered.");
  return credentialJson(credential);
}

/** Why the browser refused, in words (it was cancelled, it timed out, …). */
export function passkeyErrorText(error: unknown): string {
  if (error instanceof DOMException) {
    if (error.name === "NotAllowedError") return "Cancelled or timed out. Try again.";
    if (error.name === "InvalidStateError") return "This device has a passkey for this account already.";
    if (error.name === "SecurityError") return "Passkeys need HTTPS (or localhost) and the right host name.";
  }
  return "The passkey did not work. Try again or use a code.";
}
