import { describe, expect, it } from "vitest";

import { prototypesFrom } from "./prototypes";
import type { Prototype } from "./prototypes";

const TABLE: Prototype = {
  id: "companies-density",
  screen: "Companies table",
  route: "/empresas",
  question: "Which row density reads best at laptop width?",
  variants: ["A", "B", "C"],
};

const SECTOR: Prototype = { ...TABLE, id: "sector-header", screen: "Sector header", route: "/setores/energia" };

describe("prototype registry", () => {
  it("lists the prototype each registration file exports, by screen", () => {
    const modules = {
      "/src/routes/SectorPage.prototype.ts": { prototype: SECTOR },
      "/src/components/CompaniesTable.prototype.ts": { prototype: TABLE },
    };

    expect(prototypesFrom(modules)).toEqual([TABLE, SECTOR]);
  });

  it("is empty when no file registers a prototype", () => {
    expect(prototypesFrom({})).toEqual([]);
  });
});
