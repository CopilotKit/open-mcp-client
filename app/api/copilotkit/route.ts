import {
  CopilotRuntime,
  copilotRuntimeNextJSAppRouterEndpoint,
  langGraphPlatformEndpoint,
  LangChainAdapter
} from "@copilotkit/runtime";
import { NextRequest } from "next/server";
import { ChatOpenAI } from "@langchain/openai";

// You can use any service adapter here for multi-agent support.
const serviceAdapter = new LangChainAdapter({
  chainFn: async ({ messages, tools }) => {
    return (ollamaModel
      ? model.bindTools(tools)
      : model.bindTools(tools, { strict: true })).stream(messages);
  },
})

const ollamaModel = process.env.OLLAMA_MODEL;
const model = new ChatOpenAI(ollamaModel ? {
  modelName: ollamaModel,
  temperature: 0,
  apiKey: "ollama",
  configuration: { baseURL: process.env.OLLAMA_BASE_URL || "http://127.0.0.1:11434/v1" },
} : {
  modelName: "gpt-4o-mini",
  temperature: 0,
  apiKey: process.env["OPENAI_API_KEY"],
});

const runtime = new CopilotRuntime({
  remoteEndpoints: [
    langGraphPlatformEndpoint({
      deploymentUrl: `${process.env.AGENT_DEPLOYMENT_URL || 'http://localhost:8123'}`,
      langsmithApiKey: process.env.LANGSMITH_API_KEY,
      agents: [
        {
          name: 'sample_agent', 
          description: 'A helpful LLM agent.',
        }
      ]
    }),
  ],
});

export const POST = async (req: NextRequest) => {
  const { handleRequest } = copilotRuntimeNextJSAppRouterEndpoint({
    runtime,
    serviceAdapter,
    endpoint: "/api/copilotkit",
  });

  return handleRequest(req);
};