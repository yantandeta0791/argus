// Run only against a disposable instance with docs/iris.toml.
const { chromium } = require("playwright-core");
const assert = require("node:assert/strict");
(async () => {
  const b = await chromium.launch({ channel: "chrome" });
  try {
    for (const width of [1440, 390]) {
      const p = await b.newPage({ viewport: { width, height: 930 } });
      p.setDefaultTimeout(3500);
      const errors = [];
      p.on("pageerror", (e) => {
        console.error(e.message);
        errors.push(e.message);
      });
      p.on("response", (r) => {
        if (!r.ok()) errors.push(r.status() + " " + r.url().split("?")[0]);
      });
      const hit = async (s) => {
        await p.locator(s).first().click();
        await p.waitForSelector("body:not([aria-busy])", { state: "attached" });
      };
      const nav = async (name) => {
        if (width < 866) await hit(".goMenu");
        await hit(
          (width < 866 ? "dialog " : "nav ") + '[data-page="' + name + '"]',
        );
      };
      const check = async (view) => {
        await p.waitForSelector('body[data-view="' + view + '"] main');
        if (process.env.IRIS_SHOTS)
          await p.screenshot({
            path: process.env.IRIS_SHOTS + "/" + view + width + ".png",
          });
        assert.ok(
          await p.evaluate(
            () => document.documentElement.scrollWidth <= innerWidth + 1,
          ),
          view + " overflow",
        );
      };
      await p.goto("http://127.0.0.1:8789/iris");
      await check("home");
      await p.fill("#ask textarea", "What needs review?");
      await hit("#ask .submit");
      await check("chat");
      assert.equal(await p.locator(".proof").count(), 3);
      await hit('[data-cite="0-1"]');
      if (width === 390) {
        await p.waitForSelector("dialog .proof.selected");
        await hit("dialog [data-act=close]");
      }
      await hit("[data-savechat]");
      await hit("dialog [data-act=newProject]");
      await p.fill("dialog [name=name]", "Review " + width);
      await hit("dialog .primary");
      await check("project");
      await hit("[data-projectview=Instructions]");
      await p.fill("#notes", "Summarize key dates");
      await hit("form.fields button");
      await nav("Knowledge");
      await check("knowledge");
      await p.fill("[data-find]", "invoice");
      await p.waitForFunction(
        () => document.querySelectorAll(".assetLine").length === 1,
      );
      await hit(".assetLine");
      await hit("[data-saving]");
      await hit('[data-target="0"]');
      await nav("Projects");
      await check("projects");
      await hit(".projectCard");
      await hit("[data-projectview=Knowledge]");
      await p.reload();
      await hit("[data-projectview=Knowledge]");
      await p.waitForSelector(".assetLine");
      await nav("Agents");
      await hit("[data-act=newAgent]");
      await p.fill("[name=name]", "Review " + width);
      await p.selectOption("[name=cadence]", "Every Friday");
      await hit("dialog .primary");
      await check("agents");
      await hit("[data-togglebot]");
      await hit("[data-run]");
      await check("chat");
      await nav("Agents");
      await hit('[data-agentview="Run history"]');
      await p.waitForSelector(".runs [data-thread]");
      await nav("App store");
      await check("store");
      await hit('[data-it="0"]');
      await hit("dialog [data-act=close]");
      await hit("[data-filter=Skills]");
      await hit('#items button:has-text("Renewal brief")');
      await check("app");
      await hit("[data-install]");
      await nav("My apps");
      await check("library");
      await hit('.appRow:has-text("Renewal brief") .pin');
      await hit('.pinlist button:has-text("Renewal brief")');
      await hit("#ask .submit");
      await p.waitForSelector(".answer");
      await nav("My apps");
      await hit('.appRow:has-text("Renewal brief") .appName');
      await hit("[data-remove]");
      if (width === 1440) {
        await nav("App store");
        await hit('button:has-text("Contract summaries")');
        await hit("[data-request]");
        await p.fill("[name=reason]", "Pilot");
        await hit("dialog .primary");
        await hit(".goAdmin");
        await check("admin");
        await hit("[data-review]");
        await hit("[data-approve]");
        await hit('[data-adminview="Approved access"]');
        await hit("[data-grant]");
        await hit("[data-revoke]");
        await hit('[data-adminview="Domains & models"]');
        await hit("[data-policy]");
        await hit("[data-model=off]");
        await hit("[data-adminview=Activity]");
        await p.waitForSelector(".runs .itemLine");
      } else {
        await hit(".goMenu");
        await hit("dialog [data-go=admin]");
        await check("admin");
      }
      await nav("Workspace");
      await p.keyboard.press("Control+k");
      await check("discover");
      await hit('[data-category="Teams"]');
      await p.selectOption("#discoveryOwner", "Finance");
      assert.equal(await p.locator(".found [data-team]").count(), 1);
      await hit('.found [data-team="Finance"]');
      assert.equal(await p.locator(".found [data-workflow]").count(), 1);
      await hit('header [data-discover="All"]');
      await p.fill("#discoveryQuery", "NoMatchesHere");
      await p.waitForSelector(".found .quiet");
      await p.selectOption("#discoverySource", "Finance summary");
      await p.fill("#discoveryQuery", "invoice");
      await hit(".found [data-asset]");
      await hit("dialog [data-favorite]");
      await nav("Workspace");
      await p.reload();
      await hit('[data-shelf="Pinned"]');
      await hit('.shelf button:has-text("Net sales")');
      await hit("dialog [data-favorite]");
      await hit('[data-discover="Workflows"]');
      await p.selectOption("#discoveryOwner", "Finance");
      await hit(".found [data-workflow]");
      await hit("dialog [data-prepare]");
      assert.match(await p.inputValue("#ask textarea"), /net sales/i);
      await hit("#ask .submit");
      assert.equal(await p.locator(".proof").count(), 2);
      await hit('[data-rating="needs_review"]');
      await hit('[data-favorite="chat"]');
      await p.waitForSelector('[data-favorite="chat"][aria-pressed="true"]');
      await hit("[data-brief]");
      assert.match(await p.inputValue("#draftBrief"), /42,000/);
      await hit("dialog [data-act=close]");
      await hit("[data-automate]");
      assert.equal(await p.inputValue("dialog [name=cadence]"), "Manual");
      assert.equal(await p.inputValue("dialog [name=term]"), "Northwind");
      assert.equal(
        await p.locator("#review option:checked").innerText(),
        "Skill · Revenue review",
      );
      await hit("dialog .primary");
      await p.waitForSelector(".bot");
      if (width < 866) await hit(".goMenu");
      await hit(width < 866 ? "dialog [data-go=admin]" : ".goAdmin");
      await hit('[data-adminview="Traces"]');
      await p.waitForSelector('.traceRow:has-text("Needs review")');
      await check("admin");
      assert.deepEqual(errors, []);
      console.log(width, "passed");
      await p.close();
    }
  } finally {
    await b.close();
  }
})();
