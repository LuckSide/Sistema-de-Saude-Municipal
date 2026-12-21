import test from "node:test";
import assert from "node:assert";
import { API_TIMEOUT_MS, timeoutParaRequisicao } from "../src/utils/apiTimeout.ts";

test("requisição comum recebe o timeout padrão (aba congelada não trava a tela)", () => {
  assert.strictEqual(timeoutParaRequisicao({ a: 1 }, undefined), API_TIMEOUT_MS);
  assert.strictEqual(timeoutParaRequisicao(null, API_TIMEOUT_MS), API_TIMEOUT_MS);
});

test("upload (FormData) fica sem teto por padrão", () => {
  const fd = new FormData();
  fd.append("arquivo", new Blob(["x"]), "laudo.pdf");
  assert.strictEqual(timeoutParaRequisicao(fd, undefined), 0);
  assert.strictEqual(timeoutParaRequisicao(fd, API_TIMEOUT_MS), 0);
});

test("timeout próprio do chamador é preservado, inclusive em upload", () => {
  assert.strictEqual(timeoutParaRequisicao({ a: 1 }, 5000), 5000);
  assert.strictEqual(timeoutParaRequisicao(new FormData(), 120000), 120000);
  assert.strictEqual(timeoutParaRequisicao(new FormData(), 0), 0);
});
