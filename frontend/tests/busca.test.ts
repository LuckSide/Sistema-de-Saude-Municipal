import test from "node:test";
import assert from "node:assert";
import { incluiBusca, normalizarBusca } from "../src/utils/busca.ts";

test("normalizarBusca remove acentos e caixa", () => {
  assert.strictEqual(normalizarBusca("  MÉDICO da Unidade  "), "medico da unidade");
  assert.strictEqual(normalizarBusca("JOÃO / JOANA"), "joao / joana");
  assert.strictEqual(normalizarBusca(null), "");
});

test("incluiBusca encontra texto acentuado digitando sem acento", () => {
  assert.strictEqual(incluiBusca("Médico da Unidade / Responsável Técnico", "medico"), true);
  assert.strictEqual(incluiBusca("Médico da Unidade / Responsável Técnico", "responsavel tecnico"), true);
  assert.strictEqual(incluiBusca("Dr. João Álvares", "joao alvares"), true);
  assert.strictEqual(incluiBusca("Cardiologia", "pediatria"), false);
  assert.strictEqual(incluiBusca("qualquer", ""), true);
});
