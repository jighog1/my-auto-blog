import satori from "satori";
import { SITE } from "@/config";
import loadGoogleFonts from "../loadGoogleFont";

export default async () =>
  satori(
    {
      type: "div",
      props: {
        style: {
          background: "#f7f6f2",
          color: "#1b1f23",
          width: "100%",
          height: "100%",
          display: "flex",
          flexDirection: "column",
          justifyContent: "space-between",
          padding: "64px 72px",
          borderTop: "18px solid #1757d3",
          fontFamily: "Noto Sans KR",
        },
        children: [
          {
            type: "div",
            props: {
              style: {
                display: "flex",
                color: "#1757d3",
                fontSize: 26,
                fontWeight: 700,
              },
              children: "fivejh",
            },
          },
          {
            type: "div",
            props: {
              style: { display: "flex", flexDirection: "column" },
              children: [
                {
                  type: "div",
                  props: {
                    style: {
                      display: "flex",
                      fontSize: 88,
                      fontWeight: 700,
                      letterSpacing: "-4px",
                    },
                    children: SITE.title,
                  },
                },
                {
                  type: "div",
                  props: {
                    style: {
                      display: "flex",
                      marginTop: 18,
                      fontSize: 36,
                      color: "#62676f",
                    },
                    children: SITE.tagline,
                  },
                },
              ],
            },
          },
          {
            type: "div",
            props: {
              style: {
                display: "flex",
                justifyContent: "space-between",
                fontSize: 24,
                color: "#62676f",
              },
              children: ["IT · 일상 · 트렌드", new URL(SITE.website).hostname],
            },
          },
        ],
      },
    },
    {
      width: 1200,
      height: 630,
      embedFont: true,
      fonts: await loadGoogleFonts(
        "fivejh" +
          SITE.title +
          SITE.tagline +
          SITE.website +
          "IT · 일상 · 트렌드"
      ),
    }
  );
