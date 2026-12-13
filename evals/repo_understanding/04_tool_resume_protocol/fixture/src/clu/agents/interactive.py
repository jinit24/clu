class InteractiveAgent:
    def __init__(self, model, tools, context):
        self.model = model
        self.tools = tools
        self.context = context

    def run(self, user_text, resumed=False):
        messages = self.context.messages()
        if not resumed:
            messages = []
        messages.append({"role": "user", "content": user_text})
        self.context.add(messages[-1])
        response = self.model.complete(messages)
        self.context.add(response)
        if response.get("tool_calls"):
            tool_results = []
            for call in response["tool_calls"]:
                result = self.tools[call["name"]](**call.get("arguments", {}))
                tool_results.append({"role": "tool", "tool_call_id": call["id"], "content": result})
            for result in tool_results:
                self.context.add(result)
            response = self.model.complete(self.context.messages())
            self.context.add(response)
        return response
