import * as tl from 'azure-pipelines-task-lib/task';
import * as fs from 'fs';
import * as path from 'path';

async function run(): Promise<void> {
    try {
        const apiKey = tl.getInput('apiKey', true)!;
        tl.setVariable('apiKey', apiKey, true);  // Mark as secret to mask in logs
        const tmdlPath = tl.getPathInput('path', false) || tl.getVariable('Build.SourcesDirectory')!;
        const profileId = tl.getInput('profileId', false);
        const failOnGate = tl.getBoolInput('failOnGate', false) ?? true;
        const apiUrl = tl.getInput('apiUrl', false) || 'https://pbiscore.com';

        if (!apiUrl.startsWith('https://')) {
            tl.setResult(tl.TaskResult.Failed,
                'API URL must use HTTPS to protect your API key in transit.');
            return;
        }

        // Collect TMDL files
        const tmdlFiles = collectTmdlFiles(tmdlPath);
        if (tmdlFiles.length === 0) {
            tl.setResult(tl.TaskResult.Failed, `No .tmdl files found in: ${tmdlPath}`);
            return;
        }
        console.log(`Found ${tmdlFiles.length} TMDL file(s)`);

        // Build form data
        const formData = new FormData();
        for (const filePath of tmdlFiles) {
            const content = fs.readFileSync(filePath);
            const relativePath = path.relative(tmdlPath, filePath);
            formData.append('files', new Blob([content]), relativePath);
        }
        formData.append('format', 'json');
        if (profileId) formData.append('profile_id', profileId);

        // Call API
        console.log('Running PBI Score audit...');
        const response = await fetch(`${apiUrl}/api/v1/audit`, {
            method: 'POST',
            headers: { 'Authorization': `Bearer ${apiKey}` },
            body: formData,
        });

        if (!response.ok) {
            const text = await response.text();
            // Sanitize to prevent pipeline command injection
            const sanitized = text
                .substring(0, 500)
                .replace(/##vso\[/g, '#\u200B#vso[')
                .replace(/::/g, ':\u200B:');
            tl.setResult(tl.TaskResult.Failed, `API error ${response.status}: ${sanitized}`);
            return;
        }

        const result = await response.json() as any;
        const score = result.score.overall;
        const grade = result.score.grade;
        const gatePassed = result.quality_gate?.passed ?? true;

        console.log(`Score: ${score}/100 (Grade: ${grade})`);
        console.log(`Quality Gate: ${gatePassed ? 'PASSED' : 'FAILED'}`);

        // Set output variables
        tl.setVariable('PBIScore.Score', score.toString());
        tl.setVariable('PBIScore.Grade', grade);
        tl.setVariable('PBIScore.GatePassed', gatePassed.toString());

        // Publish HTML report as artifact
        try {
            const htmlFormData = new FormData();
            for (const filePath of tmdlFiles) {
                const content = fs.readFileSync(filePath);
                const relativePath = path.relative(tmdlPath, filePath);
                htmlFormData.append('files', new Blob([content]), relativePath);
            }
            htmlFormData.append('format', 'html');
            if (profileId) htmlFormData.append('profile_id', profileId);

            const htmlResponse = await fetch(`${apiUrl}/api/v1/audit`, {
                method: 'POST',
                headers: { 'Authorization': `Bearer ${apiKey}` },
                body: htmlFormData,
            });

            if (htmlResponse.ok) {
                const htmlContent = await htmlResponse.text();
                const stagingDir = tl.getVariable('Build.StagingDirectory') || '/tmp';
                const reportPath = path.join(stagingDir, 'pbiscore-report.html');
                fs.writeFileSync(reportPath, htmlContent);
                console.log(`##vso[artifact.upload containerfolder=PBIScore;artifactname=audit-report]${reportPath}`);
            }
        } catch (e: any) {
            console.warn('HTML report generation failed: ' + e.message);
        }

        if (failOnGate && !gatePassed) {
            tl.setResult(tl.TaskResult.Failed, `Quality gate failed. Score: ${score}/100`);
        } else {
            tl.setResult(tl.TaskResult.Succeeded, `Audit passed. Score: ${score}/100`);
        }
    } catch (err: any) {
        tl.setResult(tl.TaskResult.Failed, err.message);
    }
}

function collectTmdlFiles(basePath: string): string[] {
    const files: string[] = [];
    function walk(dir: string): void {
        for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
            const full = path.join(dir, entry.name);
            if (entry.isDirectory()) walk(full);
            else if (entry.name.endsWith('.tmdl')) files.push(full);
        }
    }
    walk(basePath);
    return files;
}

run();
