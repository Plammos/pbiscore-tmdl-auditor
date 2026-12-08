const core = require('@actions/core');
const artifact = require('@actions/artifact');
const github = require('@actions/github');
const fs = require('fs');
const path = require('path');
const { FormData, File } = require('undici');

async function run() {
    try {
        const apiKey = core.getInput('api-key', { required: true });
        core.setSecret(apiKey);  // Mask API key in all log output
        const tmdlPath = core.getInput('path') || '.';
        const profileId = core.getInput('profile-id');
        const failOnGate = core.getInput('fail-on-gate') === 'true';
        const apiUrl = core.getInput('api-url');

        if (!apiUrl.startsWith('https://')) {
            throw new Error(
                `API URL must use HTTPS. Got: ${apiUrl.substring(0, 30)}... ` +
                'Set api-url to an https:// URL to protect your API key in transit.'
            );
        }

        // Collect TMDL files
        const tmdlFiles = collectTmdlFiles(tmdlPath);
        if (tmdlFiles.length === 0) {
            core.setFailed('No .tmdl files found in: ' + tmdlPath);
            return;
        }
        core.info(`Found ${tmdlFiles.length} TMDL file(s)`);

        // Call API — JSON format
        core.info('Running PBI Score audit...');
        const jsonResult = await callApi(apiUrl, apiKey, tmdlFiles, 'json', profileId);

        const score = jsonResult.score.overall;
        const grade = jsonResult.score.grade;
        const gatePassed = jsonResult.quality_gate?.passed ?? true;

        core.setOutput('score', score.toString());
        core.setOutput('grade', grade);
        core.setOutput('passed', gatePassed.toString());

        core.info(`Score: ${score}/100 (Grade: ${grade})`);
        core.info(`Quality Gate: ${gatePassed ? 'PASSED' : 'FAILED'}`);

        // Call API — SARIF format
        try {
            const sarifResult = await callApi(apiUrl, apiKey, tmdlFiles, 'sarif', profileId);
            const sarifPath = path.join(process.env.RUNNER_TEMP || '/tmp', 'pbiscore.sarif');
            fs.writeFileSync(sarifPath, JSON.stringify(sarifResult, null, 2));
            core.info(`SARIF report saved to ${sarifPath}`);
            core.setOutput('sarif-path', sarifPath);
        } catch (e) {
            core.warning('SARIF generation failed: ' + e.message);
        }

        // Call API — HTML format
        try {
            const htmlResult = await callApiRaw(apiUrl, apiKey, tmdlFiles, 'html', profileId);
            const htmlPath = path.join(process.env.RUNNER_TEMP || '/tmp', 'pbiscore-report.html');
            fs.writeFileSync(htmlPath, htmlResult);
            core.setOutput('report-path', htmlPath);

            const { DefaultArtifactClient } = require('@actions/artifact');
            const artifactClient = new DefaultArtifactClient();
            await artifactClient.uploadArtifact('pbiscore-report', [htmlPath], path.dirname(htmlPath));
            core.info('HTML report uploaded as artifact');
        } catch (e) {
            core.warning('HTML report generation failed: ' + e.message);
        }

        // Post PR comment
        if (github.context.payload.pull_request) {
            await postPrComment(jsonResult, gatePassed);
        }

        // Fail if quality gate failed
        if (failOnGate && !gatePassed) {
            core.setFailed(`Quality gate failed. Score: ${score}/100`);
        }
    } catch (error) {
        core.setFailed(error.message);
    }
}

function collectTmdlFiles(basePath) {
    const files = [];
    function walk(dir) {
        for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
            const full = path.join(dir, entry.name);
            if (entry.isDirectory()) walk(full);
            else if (entry.name.endsWith('.tmdl')) files.push(full);
        }
    }
    walk(basePath);
    return files;
}

async function callApi(apiUrl, apiKey, files, format, profileId) {
    const resp = await callApiRaw(apiUrl, apiKey, files, format, profileId);
    return JSON.parse(resp);
}

async function callApiRaw(apiUrl, apiKey, files, format, profileId) {
    const formData = new FormData();
    for (const filePath of files) {
        const content = fs.readFileSync(filePath);
        const relativePath = path.relative('.', filePath);
        formData.append('files', new File([content], relativePath));
    }
    formData.append('format', format);
    if (profileId) formData.append('profile_id', profileId);

    const response = await fetch(`${apiUrl}/api/v1/audit`, {
        method: 'POST',
        headers: { 'Authorization': `Bearer ${apiKey}` },
        body: formData,
    });

    if (!response.ok) {
        const text = await response.text();
        // Sanitize response to prevent CI command injection via :: or ##vso[ sequences
        const sanitized = text
            .substring(0, 500)
            .replace(/::/g, ':\u200B:')
            .replace(/##vso\[/g, '#\u200B#vso[');
        throw new Error(`API error ${response.status}: ${sanitized}`);
    }

    return await response.text();
}

async function postPrComment(result, gatePassed) {
    const token = process.env.GITHUB_TOKEN;
    if (!token) return;

    const octokit = github.getOctokit(token);
    const { owner, repo } = github.context.repo;
    const prNumber = github.context.payload.pull_request.number;

    const icon = gatePassed ? 'v' : 'x';
    const score = result.score.overall;
    const grade = result.score.grade;
    const total = result.violation_counts.total;

    const body = [
        `## ${icon} PBI Score Audit - ${score}/100 (Grade ${grade})`,
        '',
        `| Dimension | Score |`,
        `|-----------|-------|`,
        `| Naming | ${result.score.naming} |`,
        `| DAX | ${result.score.dax} |`,
        `| Relacionamentos | ${result.score.relationships} |`,
        `| Governance | ${result.score.governance} |`,
        '',
        `**Violations:** ${total} total`,
        '',
        gatePassed
            ? 'Quality gate passed'
            : 'Quality gate **failed** - check the HTML report artifact for details',
    ].join('\n');

    await octokit.rest.issues.createComment({ owner, repo, issue_number: prNumber, body });
}

run();
