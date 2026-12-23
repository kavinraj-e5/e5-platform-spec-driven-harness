package com.e5.subsystem.automation.component.workflowapi.access;

import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.security.KeyFactory;
import java.security.KeyPairGenerator;
import java.security.PrivateKey;
import java.security.Signature;
import java.security.spec.PKCS8EncodedKeySpec;
import java.time.Instant;
import java.util.Base64;

/**
 * Signs RS256 tokens that the workflow-api container accepts: it verifies with the public key
 * passed as APP_JWT_PUBLIC_KEY_PEM, so no identity provider is involved. Issuer and audience
 * must match AUTH0_ISSUER_URI / AUTH0_AUDIENCE in subsystem-services.yaml.
 */
final class WorkflowApiTestTokens {

    static final String ISSUER = "http://e5-qa-issuer.local/";
    static final String AUDIENCE = "workflow-api-qa";

    private WorkflowApiTestTokens() {
    }

    /** Reads a PKCS#8 PEM ("BEGIN PRIVATE KEY"), as written by {@code openssl genpkey}. */
    static PrivateKey loadPrivateKey(Path pemFile) {
        try {
            String pem = Files.readString(pemFile);
            if (!pem.contains("BEGIN PRIVATE KEY")) {
                throw new IllegalStateException(pemFile + " is not PKCS#8; create it with openssl genpkey (see README)");
            }
            byte[] der = Base64.getMimeDecoder().decode(pem.replaceAll("-----[A-Z ]+-----", ""));
            return KeyFactory.getInstance("RSA").generatePrivate(new PKCS8EncodedKeySpec(der));
        } catch (java.io.IOException | java.security.GeneralSecurityException e) {
            throw new IllegalStateException("Cannot read test signing key " + pemFile, e);
        }
    }

    /** A key the service does not trust, for wrong-signature scenarios. */
    static PrivateKey untrustedKey() {
        try {
            KeyPairGenerator generator = KeyPairGenerator.getInstance("RSA");
            generator.initialize(2048);
            return generator.generateKeyPair().getPrivate();
        } catch (java.security.GeneralSecurityException e) {
            throw new IllegalStateException(e);
        }
    }

    /** {@code clientId} goes into {@code azp}; the service looks it up in {@code clients.client_id}. */
    static String sign(PrivateKey key, String clientId) {
        long now = Instant.now().getEpochSecond();
        String header = encode("{\"alg\":\"RS256\",\"typ\":\"JWT\"}");
        String payload = encode(("{\"iss\":\"%s\",\"aud\":\"%s\",\"azp\":\"%s\",\"sub\":\"%s\","
                + "\"scope\":\"workflow:submit workflow:read\",\"iat\":%d,\"exp\":%d}")
                .formatted(ISSUER, AUDIENCE, clientId, clientId, now, now + 600));
        try {
            Signature signature = Signature.getInstance("SHA256withRSA");
            signature.initSign(key);
            signature.update((header + "." + payload).getBytes(StandardCharsets.US_ASCII));
            return header + "." + payload + "." + Base64.getUrlEncoder().withoutPadding().encodeToString(signature.sign());
        } catch (java.security.GeneralSecurityException e) {
            throw new IllegalStateException("Cannot sign test token", e);
        }
    }

    private static String encode(String json) {
        return Base64.getUrlEncoder().withoutPadding().encodeToString(json.getBytes(StandardCharsets.UTF_8));
    }
}
