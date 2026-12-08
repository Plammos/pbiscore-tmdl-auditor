/**
 * pipeline-generator.js — Interactive CI/CD YAML generator
 * Reads config form, generates YAML for Azure DevOps, GitHub Actions, GitLab CI, curl.
 */
(function () {
    "use strict";

    // ─── Config ───
    var API_URL = "https://pbiscore.com";

    function getConfig() {
        return {
            modelName: document.getElementById("cfg-model-name").value || "My Model",
            format: document.getElementById("cfg-format").value || "json",
            failOnGate: document.getElementById("cfg-fail-gate").checked,
        };
    }

    // ─── Templates ───
    function azureTemplate(c) {
        var lines = [
            "trigger:",
            "  branches:",
            "    include:",
            '      - main  # edit to match your branch',
            "  paths:",
            "    include:",
            '      - "**/*.tmdl"',
            "",
            "pool:",
            "  vmImage: ubuntu-latest",
            "",
            "variables:",
            "  - group: PBIScore",
            "",
            "steps:",
            "  - script: |",
            "      echo \"Finding TMDL files...\"",
            '      FILES=$(find . -name "*.tmdl" -type f)',
            '      if [ -z "$FILES" ]; then',
            '        echo "##[error]No .tmdl files found"',
            "        exit 1",
            "      fi",
            "",
            "      CURL_ARGS=\"\"",
            '      for f in $FILES; do',
            '        CURL_ARGS="$CURL_ARGS -F files=@$f"',
            "      done",
            "",
            "      RESPONSE=$(curl -s -w \"\\n%{http_code}\" \\",
            '        -X POST ' + API_URL + '/api/v1/audit \\',
            '        -H "Authorization: Bearer $(PBISCORE_API_KEY)" \\',
            '        $CURL_ARGS \\',
            '        -F "format=' + c.format + '" \\',
            '        -F "model_name=' + c.modelName + '")',
            "",
            '      HTTP_CODE=$(echo "$RESPONSE" | tail -1)',
            '      BODY=$(echo "$RESPONSE" | sed \\$d)',
            "",
            '      if [ "$HTTP_CODE" != "200" ]; then',
            '        echo "##[error]API returned HTTP $HTTP_CODE"',
            '        echo "$BODY"',
            "        exit 1",
            "      fi",
            "",
        ];

        if (c.format === "json") {
            lines.push(
                '      SCORE=$(echo "$BODY" | jq -r ".score.overall")',
                '      GRADE=$(echo "$BODY" | jq -r ".score.grade")',
                '      GATE=$(echo "$BODY" | jq -r ".quality_gate.passed")',
                '      echo "Score: $SCORE ($GRADE)"',
                ""
            );
            if (c.failOnGate) {
                lines.push(
                    '      if [ "$GATE" = "false" ]; then',
                    '        echo "##[error]Quality gate FAILED (score: $SCORE)"',
                    "        exit 1",
                    "      else",
                    '        echo "##[section]Quality gate passed (score: $SCORE)"',
                    "      fi"
                );
            }
        }

        if (c.format === "sarif" || c.format === "html") {
            lines.push(
                '      echo "$BODY" > results.' + c.format,
                "    displayName: PBI Score Audit",
                "",
                "  - task: PublishBuildArtifacts@1",
                "    inputs:",
                '      pathToPublish: results.' + c.format,
                '      artifactName: pbiscore-report'
            );
        } else {
            lines.push("    displayName: PBI Score Audit");
        }

        return lines.join("\n");
    }

    function githubTemplate(c) {
        var lines = [
            "name: PBI Score Audit",
            "",
            "on:",
            "  pull_request:",
            "    paths:",
            '      - "**/*.tmdl"',
            "  push:",
            "    branches:",
            "      - main  # edit to match your branch",
            "",
            "jobs:",
            "  audit:",
            "    runs-on: ubuntu-latest",
            "    steps:",
            "      - uses: actions/checkout@v4",
            "",
            "      - name: Run PBI Score Audit",
            "        run: |",
            '          FILES=$(find . -name "*.tmdl" -type f)',
            '          if [ -z "$FILES" ]; then',
            '            echo "::error::No .tmdl files found"',
            "            exit 1",
            "          fi",
            "",
            "          CURL_ARGS=\"\"",
            '          for f in $FILES; do',
            '            CURL_ARGS="$CURL_ARGS -F files=@$f"',
            "          done",
            "",
            "          RESPONSE=$(curl -s -w \"\\n%{http_code}\" \\",
            '            -X POST ' + API_URL + '/api/v1/audit \\',
            '            -H "Authorization: Bearer ${{ secrets.PBISCORE_API_KEY }}" \\',
            '            $CURL_ARGS \\',
            '            -F "format=' + c.format + '" \\',
            '            -F "model_name=' + c.modelName + '")',
            "",
            '          HTTP_CODE=$(echo "$RESPONSE" | tail -1)',
            '          BODY=$(echo "$RESPONSE" | sed \\$d)',
            "",
            '          if [ "$HTTP_CODE" != "200" ]; then',
            '            echo "::error::API returned HTTP $HTTP_CODE"',
            '            echo "$BODY"',
            "            exit 1",
            "          fi",
            "",
        ];

        if (c.format === "json") {
            lines.push(
                '          SCORE=$(echo "$BODY" | jq -r ".score.overall")',
                '          GRADE=$(echo "$BODY" | jq -r ".score.grade")',
                '          GATE=$(echo "$BODY" | jq -r ".quality_gate.passed")',
                '          echo "### PBI Score: $SCORE ($GRADE)" >> $GITHUB_STEP_SUMMARY',
                ""
            );
            if (c.failOnGate) {
                lines.push(
                    '          if [ "$GATE" = "false" ]; then',
                    '            echo "::error::Quality gate FAILED (score: $SCORE)"',
                    "            exit 1",
                    "          fi"
                );
            }
        }

        if (c.format === "sarif" || c.format === "html") {
            lines.push(
                '          echo "$BODY" > results.' + c.format,
                "",
                "      - name: Upload Report",
                "        uses: actions/upload-artifact@v4",
                "        with:",
                "          name: pbiscore-report",
                '          path: results.' + c.format
            );
            if (c.format === "sarif") {
                lines.push(
                    "",
                    "      - name: Upload SARIF",
                    "        uses: github/codeql-action/upload-sarif@v3",
                    "        with:",
                    '          sarif_file: results.sarif'
                );
            }
        }

        return lines.join("\n");
    }

    function gitlabTemplate(c) {
        var lines = [
            "pbiscore-audit:",
            "  image: ubuntu:latest",
            "  before_script:",
            "    - apt-get update -qq && apt-get install -y -qq curl jq > /dev/null",
            "  script:",
            '    - FILES=$(find . -name "*.tmdl" -type f)',
            '    - |',
            '      if [ -z "$FILES" ]; then',
            '        echo "No .tmdl files found"',
            '        exit 1',
            '      fi',
            '    - |',
            '      CURL_ARGS=""',
            '      for f in $FILES; do',
            '        CURL_ARGS="$CURL_ARGS -F files=@$f"',
            '      done',
            '    - |',
            "      RESPONSE=$(curl -s -w \"\\n%{http_code}\" \\",
            '        -X POST ' + API_URL + '/api/v1/audit \\',
            '        -H "Authorization: Bearer $PBISCORE_API_KEY" \\',
            '        $CURL_ARGS \\',
            '        -F "format=' + c.format + '" \\',
            '        -F "model_name=' + c.modelName + '")',
            '      HTTP_CODE=$(echo "$RESPONSE" | tail -1)',
            '      BODY=$(echo "$RESPONSE" | sed \\$d)',
            '      if [ "$HTTP_CODE" != "200" ]; then',
            '        echo "API returned HTTP $HTTP_CODE"',
            '        echo "$BODY"',
            '        exit 1',
            '      fi',
            "",
        ];

        if (c.format === "json") {
            lines.push(
                '    - SCORE=$(echo "$BODY" | jq -r ".score.overall")',
                '    - GRADE=$(echo "$BODY" | jq -r ".score.grade")',
                '    - GATE=$(echo "$BODY" | jq -r ".quality_gate.passed")',
                '    - echo "Score: $SCORE ($GRADE)"',
                ""
            );
            if (c.failOnGate) {
                lines.push(
                    '    - |',
                    '      if [ "$GATE" = "false" ]; then',
                    '        echo "Quality gate FAILED"',
                    '        exit 1',
                    '      fi'
                );
            }
        }

        if (c.format === "sarif" || c.format === "html") {
            lines.push(
                '    - echo "$BODY" > results.' + c.format
            );
        }

        lines.push(
            "  rules:",
            "    - if: $CI_PIPELINE_SOURCE == \"merge_request_event\"",
            "      changes:",
            '        - "**/*.tmdl"',
            '    - if: $CI_COMMIT_BRANCH == "main"  # edit to match your branch'
        );

        if (c.format === "sarif") {
            lines.push(
                "  artifacts:",
                "    reports:",
                "      sast: results.sarif"
            );
        } else if (c.format === "html") {
            lines.push(
                "  artifacts:",
                "    paths:",
                "      - results.html"
            );
        }

        return lines.join("\n");
    }

    function curlTemplate(c) {
        var lines = [
            "# Single file audit",
            "curl -X POST " + API_URL + "/api/v1/audit \\",
            '  -H "Authorization: Bearer $PBISCORE_API_KEY" \\',
            '  -F "files=@path/to/model.tmdl" \\',
            '  -F "format=' + c.format + '" \\',
            '  -F "model_name=' + c.modelName + '"',
            "",
            "# All .tmdl files in directory",
            'find . -name "*.tmdl" -type f \\',
            '  -exec echo "-F files=@{}" \\; | \\',
            "  xargs curl -X POST " + API_URL + "/api/v1/audit \\",
            '    -H "Authorization: Bearer $PBISCORE_API_KEY" \\',
            '    -F "format=' + c.format + '" \\',
            '    -F "model_name=' + c.modelName + '"',
        ];

        if (c.format === "json" && c.failOnGate) {
            lines.push(
                "",
                "# With quality gate check",
                'RESULT=$(curl -s -X POST ' + API_URL + '/api/v1/audit \\',
                '  -H "Authorization: Bearer $PBISCORE_API_KEY" \\',
                '  -F "files=@path/to/model.tmdl" \\',
                '  -F "format=json" \\',
                '  -F "model_name=' + c.modelName + '")',
                "",
                'GATE=$(echo "$RESULT" | jq -r ".quality_gate.passed")',
                'SCORE=$(echo "$RESULT" | jq -r ".score.overall")',
                'echo "Score: $SCORE — Gate: $GATE"',
                '[ "$GATE" = "true" ] || exit 1'
            );
        }

        return lines.join("\n");
    }

    // ─── Tab Switching ───
    var tabList = document.querySelector(".pipeline-tabs");
    if (!tabList) return;

    var tabs = Array.prototype.slice.call(tabList.querySelectorAll(".pipeline-tab"));
    var panels = tabs.map(function (tab) {
        return document.getElementById(tab.getAttribute("aria-controls"));
    });

    function activateTab(tab) {
        tabs.forEach(function (t) { t.setAttribute("aria-selected", "false"); t.tabIndex = -1; });
        panels.forEach(function (p) { p.classList.remove("active"); });

        tab.setAttribute("aria-selected", "true");
        tab.tabIndex = 0;
        tab.focus();
        var panel = document.getElementById(tab.getAttribute("aria-controls"));
        if (panel) panel.classList.add("active");
    }

    tabs.forEach(function (tab) {
        tab.addEventListener("click", function () { activateTab(tab); });
    });

    tabList.addEventListener("keydown", function (e) {
        var idx = tabs.indexOf(document.activeElement);
        if (idx < 0) return;

        var newIdx;
        if (e.key === "ArrowRight") { newIdx = (idx + 1) % tabs.length; }
        else if (e.key === "ArrowLeft") { newIdx = (idx - 1 + tabs.length) % tabs.length; }
        else if (e.key === "Home") { newIdx = 0; }
        else if (e.key === "End") { newIdx = tabs.length - 1; }
        else { return; }

        e.preventDefault();
        activateTab(tabs[newIdx]);
    });

    // ─── Regeneration ───
    var generators = {
        "panel-azure": azureTemplate,
        "panel-github": githubTemplate,
        "panel-gitlab": gitlabTemplate,
        "panel-curl": curlTemplate,
    };

    function regenerate() {
        var cfg = getConfig();
        Object.keys(generators).forEach(function (panelId) {
            var panel = document.getElementById(panelId);
            if (!panel) return;
            var pre = panel.querySelector("pre.code-block");
            if (!pre) return;
            // Preserve copy button by only updating the text node
            var yaml = generators[panelId](cfg);
            // Remove existing text nodes, keep button
            Array.prototype.slice.call(pre.childNodes).forEach(function (node) {
                if (node.nodeType === Node.TEXT_NODE) pre.removeChild(node);
            });
            pre.insertBefore(document.createTextNode(yaml), pre.firstChild);
        });
    }

    var debounceTimer;
    function debouncedRegenerate() {
        clearTimeout(debounceTimer);
        debounceTimer = setTimeout(regenerate, 150);
    }

    var configForm = document.querySelector(".pipeline-config");
    if (configForm) {
        configForm.addEventListener("input", debouncedRegenerate);
        configForm.addEventListener("change", debouncedRegenerate);
    }

    // Initial generation
    regenerate();
})();
