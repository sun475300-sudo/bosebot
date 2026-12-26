# Bonded Exhibition Hall Chatbot (bonded-exhibition-chatbot)

[한국어](README.md) | **English**

Ask a question about **bonded exhibition halls** in Korea, places where foreign goods can be put on show, and this chatbot answers with the law behind it.
It runs on your own computer and you use it in a web browser.

![Chatbot screen](docs/images/chat.png)

| No. | What it is |
|---|---|
| 1 | Common questions. Click one to get its answer. |
| 2 | Type your own question here, in Korean. |
| 3 | The answer. Click **상세 보기** (details) for the explanation and the legal basis. |
| 4 | Language menu. It changes only the guide text. The legal content stays in Korean. |

> The chatbot understands Korean questions best. If you do not read Korean, click a question on the left and use your browser's translate feature.

## What is a bonded exhibition hall?

![How goods move](docs/images/bonded-hall-en.svg)

Imagine you bring goods from abroad to a trade fair in Korea. You do not know yet if anyone will buy them, so you do not want to pay import tax first.
A bonded exhibition hall is a place where **customs lets you show such goods before import tax is paid**.
After the show you can send the goods back overseas, or finish the import process and sell them in Korea.

The chatbot answers questions such as "Can I sell goods on the spot?" and "Which documents do I need?"

## Main features

- Covers 55 questions in 12 categories, each with a short answer, an explanation and the legal basis.
- Finds the closest question even if yours has a typing error or different wording.
- Tells you whom to contact when it has no answer.
- Saves a chat as a text, JSON, CSV or HTML file, and lets you rate each answer.
- Has admin pages for managing questions, answers and usage statistics.

## Getting started

You need an internet connection and Python 3.11 or newer. The first start can take a few minutes because it downloads what it needs.

### 1. Install Python

Download it from [python.org](https://www.python.org/downloads/) and install it.
On Windows, tick **Add python.exe to PATH** on the first screen of the installer.

### 2. Download the chatbot

Click the green **Code** button at the top of this page, choose **Download ZIP**, and unzip the file.
If you use Git, you can run this instead:

```bash
git clone https://github.com/sun475300-sudo/bonded-exhibition-chatbot.git
cd bonded-exhibition-chatbot
```

### 3. Start it

| Computer | What to do |
|---|---|
| Windows | Double-click `start.bat` in the folder. |
| Mac, Linux | Open a terminal in the folder and run `bash start.sh`. |

When the black window shows `Running on http://127.0.0.1:8080`, it is ready. Keep that window open.

### 4. Use it

Open **http://localhost:8080** in your browser. You will see the screen shown above.
To stop, press `Ctrl` and `C` together in the black window.

## How does it find an answer?

```mermaid
flowchart LR
    A["You ask"] --> B["Fix typing errors<br>and add similar words"]
    B --> C["Look for the closest<br>of 55 prepared questions"]
    C -->|Found| D["Show the answer<br>and the law"]
    C -->|Not found| E["Tell you<br>whom to contact"]
```

Answers come from prepared content, so you need no paid AI service and no account.

> **Please note:** the answers are general guidance. The real decision depends on your goods and situation, so check with the customs office in charge or the Korea Customs Service call center (dial 125 in Korea).

## If something goes wrong

| Problem | Fix |
|---|---|
| It says `python` was not found | Install Python again and tick **Add python.exe to PATH**. |
| The installation stops halfway | Check your internet connection and start again. |
| It says port 8080 is already in use | Run `start.bat --port 8081` and open http://localhost:8081. |
| The browser shows nothing | Check that the black window is still open. |

## What is in each folder?

```text
bonded-exhibition-chatbot/
├── start.bat, start.sh   start the chatbot
├── web_server.py         web page server
├── web/                  the pages you see in the browser
├── src/                  the part that finds answers
├── app/                  newer API server for other programs
├── data/                 questions, answers and legal texts
├── config/, templates/   settings and answer templates
├── tests/                automatic tests
├── scripts/, deploy/     helper tools and server setup
├── docs/                 detailed documents (in Korean)
└── archive/              old records, not used any more
```

## Built with

| Area | Used here |
|---|---|
| Language | Python 3.11 or newer |
| Servers | Flask (web pages), FastAPI (newer API) |
| Finding answers | Keywords, TF-IDF, BM25 and question variants. With Sentence Transformers installed, it also finds questions with a similar meaning. |
| Storage | SQLite and JSON files |
| Deployment and tests | Docker, GitHub Actions, pytest |

## More documents

These documents are in Korean.

| You want to | Read |
|---|---|
| Add or manage questions and answers | [Operations manual](docs/OPERATIONS.md) |
| See the design, API and accuracy | [Technical notes](docs/TECHNICAL.md) |
| Develop | [Developer guide](docs/DEVELOPER.md) |
| Put it on a server for many users | [Deployment guide](docs/DEPLOY_GUIDE.md), [Runbook](docs/RUNBOOK.md) |

> Before you put it on a server that other people can reach, set `JWT_SECRET` and `ADMIN_USERS` in `.env`. Without them it runs with a publicly known default admin password.

## License

[To be written] This repository has no license file yet.
Legal content is based on the Korean Law Information Center and official Korea Customs Service material.
