<!-- BEGIN:nextjs-agent-rules -->

## This is NOT the Next.js you know

This version has breaking changes — APIs, conventions, and file structure may all differ from your training data. Read the relevant guide in `node_modules/next/dist/docs/` (resolved from this file's directory; in monorepos the `next` package may not be visible from the repo root) before writing any code. Heed deprecation notices.

This block is written and re-added by `next dev` — verify at `node_modules/next/dist/server/lib/generate-agent-files.js`. Removing it from a diff only re-creates the uncommitted change; committing it with your work keeps the tree clean.

<!-- END:nextjs-agent-rules -->

---

## ChargePilot Interactive Showcase — Quy tắc riêng cho `frontend/`

Áp dụng cùng với quy tắc chung ở [`../AGENTS.md`](../AGENTS.md):

- **Ứng dụng duy nhất tại `/`:** Toàn bộ trải nghiệm sản phẩm Interactive Showcase nằm ở `frontend/src/app/page.tsx` (`InteractiveShowcase`), kết hợp vai trò Resident và Operator qua scoped role sessions. Các route cũ (`/demo`, `/login`, `/resident/*`, `/operator/*`) chỉ là redirect tương thích về `/`.
- **Hợp đồng API sinh tự động (ADR-009):** Không gõ tay DTO của backend; luôn dùng type từ `frontend/src/lib/api/schema.d.ts` (đồng bộ từ `frontend/openapi.json` bằng `npm run gen:api`). Không đưa JWT lên URL/query string.
- **Kiểm chứng bắt buộc:** Chạy `npm run lint`, `npm run typecheck`, `npm test` (Vitest) và `npm run build` (Next.js 16 default Turbopack) sau khi sửa mã frontend.
- **AI logging:** Luôn mở công cụ AI ở thư mục gốc repository, không mở bên trong `frontend/`.
