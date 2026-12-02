import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { HttpResponse, http } from "msw";
import { Route, Routes } from "react-router-dom";
import { describe, expect, it } from "vitest";
import { sha256Hex } from "../api/client";
import { server } from "../mocks/server";
import { getMockDocuments } from "../mocks/state";
import { authFor, renderWithAuth, RITA_CLAIMS } from "../test/auth";
import { MAX_UPLOAD_BYTES } from "../upload/rules";
import { UploadPage } from "./UploadPage";

function renderUpload() {
  return renderWithAuth(<UploadPage />, {
    auth: authFor(RITA_CLAIMS),
    route: "/upload",
  });
}

describe("UploadPage validation", () => {
  it("requires a file", async () => {
    const user = userEvent.setup();
    renderUpload();

    await user.click(screen.getByRole("button", { name: "Upload" }));

    expect(screen.getByRole("alert")).toHaveTextContent(
      "Choose a PDF file to upload.",
    );
  });

  it("rejects a non-PDF file", async () => {
    const user = userEvent.setup({ applyAccept: false });
    renderUpload();

    await user.upload(
      screen.getByLabelText("PDF file"),
      new File(["plain text"], "notes.txt", { type: "text/plain" }),
    );
    await user.click(screen.getByRole("button", { name: "Upload" }));

    expect(screen.getByRole("alert")).toHaveTextContent(
      "Only PDF files are accepted.",
    );
  });

  it("rejects a PDF larger than 50 MB", async () => {
    const user = userEvent.setup({ applyAccept: false });
    renderUpload();

    const file = new File(["%PDF-1.4"], "large.pdf", {
      type: "application/pdf",
    });
    Object.defineProperty(file, "size", {
      value: MAX_UPLOAD_BYTES + 1,
    });

    await user.upload(screen.getByLabelText("PDF file"), file);
    await user.click(screen.getByRole("button", { name: "Upload" }));

    expect(screen.getByRole("alert")).toHaveTextContent(
      "The file is larger than 50 MB.",
    );
  });

  it("uploads a valid PDF and redirects to Files", async () => {
    const user = userEvent.setup({ applyAccept: false });
    renderWithAuth(
      <Routes>
        <Route path="/upload" element={<UploadPage />} />
        <Route path="/files" element={<div>Files page</div>} />
      </Routes>,
      { auth: authFor(RITA_CLAIMS), route: "/upload" },
    );

    await user.upload(
      screen.getByLabelText("PDF file"),
      new File(["%PDF-1.4 synthetic policy"], "policy-upload.pdf", {
        type: "application/pdf",
      }),
    );
    await user.click(screen.getByRole("button", { name: "Upload" }));

    expect(await screen.findByText("Files page")).toBeInTheDocument();

    const uploaded = getMockDocuments().find(
      (document) => document.filename === "policy-upload.pdf",
    );
    expect(uploaded).toMatchObject({
      status: "REGISTERED",
      tenant: "acme",
      uploaderId: "rita",
      mime: "application/pdf",
      docClass: "general",
      aclGroups: ["/acme/geneva"],
    });
    expect(uploaded?.sha256).toMatch(/^[a-f0-9]{64}$/);
  });

  it("signs the presigned PUT with the file's sha256", async () => {
    const user = userEvent.setup({ applyAccept: false });
    const file = new File(["%PDF-1.4 signed upload"], "signed-upload.pdf", {
      type: "application/pdf",
    });
    const expected = await sha256Hex(file);
    let sentSha256: string | null = null;
    server.use(
      http.put(
        `${window.location.origin}/mock-uploads/:docId`,
        ({ request }) => {
          sentSha256 = request.headers.get("x-amz-meta-sha256");
          return new HttpResponse(null, { status: 200 });
        },
      ),
    );

    renderWithAuth(
      <Routes>
        <Route path="/upload" element={<UploadPage />} />
        <Route path="/files" element={<div>Files page</div>} />
      </Routes>,
      { auth: authFor(RITA_CLAIMS), route: "/upload" },
    );

    await user.upload(screen.getByLabelText("PDF file"), file);
    await user.click(screen.getByRole("button", { name: "Upload" }));

    expect(await screen.findByText("Files page")).toBeInTheDocument();
    expect(sentSha256).toBe(expected);
  });
});
