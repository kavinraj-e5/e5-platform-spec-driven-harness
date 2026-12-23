package com.e5.subsystem.automation.component.workflowapi.access;

import com.e5.subsystem.qa.client.db.DatabaseClient;
import com.e5.subsystem.qa.config.QaEnvironmentConfig;
import com.e5.subsystem.qa.jgiven.BaseInfrastructureGiven;
import com.e5.subsystem.qa.jgiven.BaseInfrastructureThen;
import com.e5.subsystem.qa.jgiven.BaseInfrastructureWhen;
import com.tngtech.jgiven.annotation.ExpectedScenarioState;
import com.tngtech.jgiven.annotation.ProvidedScenarioState;
import com.tngtech.jgiven.junit5.ScenarioTest;
import org.junit.jupiter.api.Tag;
import org.junit.jupiter.api.Test;

import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.file.Path;
import java.security.PrivateKey;
import java.util.UUID;

import static org.junit.jupiter.api.Assertions.assertTrue;

/**
 * Who may call workflow-api: the first scenarios for the service, and the proof that the
 * container, its schema and test-signed tokens work together. {@code POST /v2/tasks} is a fixed
 * path, which only an admin client may call.
 *
 * <pre>./gradlew envUp -Pservices=workflow-api &amp;&amp; ./gradlew componentTest --tests '*WorkflowApiAccess*'</pre>
 */
@Tag("component")
@Tag("workflow-api")
class WorkflowApiAccessJGivenTest extends ScenarioTest<
        WorkflowApiAccessJGivenTest.Given,
        WorkflowApiAccessJGivenTest.When,
        WorkflowApiAccessJGivenTest.Then> {

    public static class Given extends BaseInfrastructureGiven<Given> {
        @ProvidedScenarioState
        String clientId;

        public Given a_registered_client(boolean admin) {
            ensureConfig();
            clientId = "qa-" + (admin ? "admin-" : "plain-") + UUID.randomUUID();
            DatabaseClient.from(config).execute(
                    "INSERT INTO workflow_api.clients (id, client_id, client_name, is_admin) VALUES (?, ?, ?, ?)",
                    UUID.randomUUID(), clientId, "QA " + clientId, admin);
            return self();
        }

        public Given a_client_that_is_not_registered() {
            clientId = "qa-unknown-" + UUID.randomUUID();
            return self();
        }
    }

    public static class When extends BaseInfrastructureWhen<When> {
        @ExpectedScenarioState
        String clientId;
        @ProvidedScenarioState
        HttpResponse<String> httpResponse;

        public When the_task_query_endpoint_is_called_without_a_token() {
            return call(null);
        }

        public When the_task_query_endpoint_is_called_with_a_token_signed_by_an_untrusted_key() {
            return call(WorkflowApiTestTokens.sign(WorkflowApiTestTokens.untrustedKey(), clientId));
        }

        public When the_task_query_endpoint_is_called_with_a_valid_token() {
            PrivateKey key = WorkflowApiTestTokens.loadPrivateKey(Path.of(
                    config.lookup("WORKFLOW_API_JWT_PRIVATE_KEY_FILE", "config/workflow-api-test-key.pem")));
            return call(WorkflowApiTestTokens.sign(key, clientId));
        }

        private When call(String token) {
            QaEnvironmentConfig cfg = config == null ? QaEnvironmentConfig.fromEnvironment() : config;
            String baseUrl = cfg.lookup("WORKFLOW_API_BASE_URL", "http://localhost:8091");
            HttpRequest.Builder request = HttpRequest.newBuilder(URI.create(baseUrl + "/v2/tasks"))
                    .header("Content-Type", "application/json")
                    .POST(HttpRequest.BodyPublishers.ofString("{}"));
            if (token != null) {
                request.header("Authorization", "Bearer " + token);
            }
            try {
                httpResponse = HttpClient.newHttpClient().send(request.build(), HttpResponse.BodyHandlers.ofString());
            } catch (java.io.IOException e) {
                throw new IllegalStateException("workflow-api unreachable at " + baseUrl, e);
            } catch (InterruptedException e) {
                Thread.currentThread().interrupt();
                throw new IllegalStateException(e);
            }
            return self();
        }
    }

    public static class Then extends BaseInfrastructureThen<Then> {
        /** Platform rule "hide the mechanics": an error names no class, table or stack frame. */
        public Then the_error_body_reveals_no_internals() {
            String body = httpResponse.body();
            assertTrue(!body.contains("Exception") && !body.contains("com.company") && !body.contains("workflow_api"),
                    "error body leaks internals: " + body);
            return self();
        }
    }

    @Test
    void a_call_without_a_token_is_rejected() {
        given().subsystem_test_configuration_is_loaded();
        when().the_task_query_endpoint_is_called_without_a_token();
        then().the_http_response_status_is(401).and().the_error_body_reveals_no_internals();
    }

    @Test
    void a_token_signed_by_an_untrusted_key_is_rejected() {
        given().subsystem_test_configuration_is_loaded().and().a_registered_client(true);
        when().the_task_query_endpoint_is_called_with_a_token_signed_by_an_untrusted_key();
        then().the_http_response_status_is(401);
    }

    @Test
    void a_valid_token_for_an_unregistered_client_is_forbidden() {
        given().subsystem_test_configuration_is_loaded().and().a_client_that_is_not_registered();
        when().the_task_query_endpoint_is_called_with_a_valid_token();
        then().the_http_response_status_is(403);
    }

    @Test
    void a_registered_client_that_is_not_admin_is_forbidden_on_a_fixed_path() {
        given().subsystem_test_configuration_is_loaded().and().a_registered_client(false);
        when().the_task_query_endpoint_is_called_with_a_valid_token();
        then().the_http_response_status_is(403).and().the_error_body_reveals_no_internals();
    }

    @Test
    void an_admin_client_passes_access_control_and_reaches_validation() {
        given().subsystem_test_configuration_is_loaded().and().a_registered_client(true);
        when().the_task_query_endpoint_is_called_with_a_valid_token();
        then().the_http_response_status_is(400).and().the_error_body_reveals_no_internals();
    }
}
