# User guide

## Set up a model

Open **Model Hub** and press **Add provider**. Choose the type and enter the API key. Then press **Add model**, load the models that the provider reports, and check what the model **can do**. HYB AI uses a model only for the abilities you select:

| Ability | Needed for |
| --- | --- |
| Chat | Every answer |
| Use tools | Tasks and agents |
| See images | Images and video frames |
| Embeddings | Search by meaning |
| Speech to text | Audio and video in languages other than English, and better results in English |
| Text to speech | Better voices |

Enter prices if you want cost estimates. When a model fails before it has written anything, HYB AI tries the next one with the same abilities, in fallback order. If you choose a model yourself in a conversation, that model is tried first.

For web research, add Brave Search, Tavily or your own SearXNG server as a provider.

## Chat or task?

**Chat** answers directly from the model, your attachments and the collections you chose for the conversation. A **task** is planned and carried out by several agents that use tools. It takes longer and uses more tokens. Start either from the **Command Center**.

Numbers such as **1** in an answer are sources. Select one to see the passage and open the file at that page or time. HYB AI removes source numbers that match no evidence and tells you so. A valid number shows that the passage exists, not that the answer reads it correctly, so check what matters.

## Files

Add files in the **Knowledge Base** or attach them to a message. Everything is processed in the background, and you can open a file to see what was extracted.

Group files in collections. If you switch off "Chat and agents may search this collection", its content is used only when you attach a file yourself.

After you add an embedding model, press **Process again** on older files to search them by meaning too.

## Tasks

Describe the result you want and add files. Under the settings button you can allow web search, allow running code, choose collections and set limits.

The **Run** section shows who worked when. Select a step to read its result. **Cancel** stops the work; **Retry missing steps** continues without repeating what is finished.

## Agents

In the **Agent Studio** you can add instructions, choose a model, remove tools, switch agents off, test them alone, and create your own based on a specialist.

## Workflows

A workflow is a list of steps you can run again. An **agent** step follows an instruction, a **tool** step runs one tool, a **condition** decides what runs next, and a **result** step puts the answer together. Write `{{input.name}}` for an input and `{{step_id}}` for the result of an earlier step. Steps that do not wait for each other run at the same time.

## Memory

HYB AI remembers only what you save: in **Settings**, or with **Remember** below an answer. You can edit, delete or set an end date for each entry, or switch memory off. A second switch, off at first, lets the planner see similar earlier tasks.
