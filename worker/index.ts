import { Container, getContainer } from "@cloudflare/containers";

interface Env {
  MCP_CONTAINER: DurableObjectNamespace<McpContainer>;
  // Secrets: `npx wrangler secret put <NAME>`, or the dashboard
  // (Workers & Pages > content-writer-mcp > Settings > Variables and Secrets).
  MCP_API_KEY: string;
  GIT_KB_TOKEN: string;
  // course notes: WordPress drafts, and the repository that stores the notes
  AISEOC_API_TOKEN: string;
  KB_REPO: string;
  // only if GIT_KB_TOKEN cannot write to KB_REPO
  KB_TOKEN?: string;
}

// The Python server runs inside this container; the Worker only forwards requests.
export class McpContainer extends Container<Env> {
  defaultPort = 8420;
  // A checked question batch waits in memory for its blind re-solve, so stay warm between calls.
  sleepAfter = "2h";

  constructor(ctx: DurableObjectState<{}>, env: Env) {
    super(ctx, env);
    this.envVars = {
      MCP_HOST: "0.0.0.0",
      MCP_PORT: "8420",
      MCP_API_KEY: env.MCP_API_KEY,
      GIT_KB_TOKEN: env.GIT_KB_TOKEN ?? "",
      AISEOC_API_TOKEN: env.AISEOC_API_TOKEN ?? "",
      KB_REPO: env.KB_REPO ?? "",
      KB_TOKEN: env.KB_TOKEN ?? "",
    };
  }
}

export default {
  async fetch(request: Request, env: Env): Promise<Response> {
    // One shared instance: question batches live in its memory.
    return getContainer(env.MCP_CONTAINER, "main").fetch(request);
  },
} satisfies ExportedHandler<Env>;
