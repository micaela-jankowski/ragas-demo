import type { PluginAPI } from '@ampcode/plugin'

export const description = 'Asks before commits, pushes, downloads, and package installs.'

// Matched anywhere in the command, so chains, `bash -c "..."`, and options
// such as `git -C dir push` are caught too.
const RISKY = [
	/\bgit\b.*\b(commit|push|merge|rebase|reset|tag|clone|pull|fetch|cherry-pick|revert|am|branch\s+-D)\b/,
	/\b(curl|wget)\b/,
	/\b(npm|pnpm|yarn|bun)\s+(i|install|add|remove|upgrade|update|ci|dlx|x)\b/,
	/\b(pip|pip3|uv|poetry|conda)\s+(install|add|remove|sync|update)\b/,
	/\b(brew|apt|apt-get|port)\s+(install|upgrade)\b/,
	/\bcargo\s+(add|install|update)\b/,
	/\bgo\s+(get|install)\b/,
	/\bgem\s+install\b/,
	/\b(npx|uvx|pipx|bunx)\s+/,
]

export function isRisky(cmd: string): boolean {
	return RISKY.some((re) => re.test(cmd))
}

export default function (amp: PluginAPI) {
	amp.on('tool.call', async (event, ctx) => {
		const cmd = amp.helpers.shellCommandFromToolCall(event)?.command
		if (!cmd || !isRisky(cmd)) return { action: 'allow' }
		try {
			const ok = await ctx.ui.confirm({
				title: 'Allow this command?',
				message: cmd,
				confirmButtonText: 'Allow',
			})
			if (ok) return { action: 'allow' }
		} catch {
			// No UI available (e.g. a script run): deny by default.
		}
		return { action: 'reject-and-continue', message: `User denied: ${cmd}` }
	})
}
