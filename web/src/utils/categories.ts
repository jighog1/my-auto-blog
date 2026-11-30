export const categories = [
  {
    id: "it",
    name: "IT",
    description: "기술 변화와 실제 업무에 쓰는 방법을 살펴봅니다.",
  },
  {
    id: "life",
    name: "일상",
    description: "장소와 생활의 선택에 필요한 시간·동선·조건을 정리합니다.",
  },
  {
    id: "trends",
    name: "트렌드",
    description: "숫자와 발표의 범위를 확인하고 변화의 의미를 짚습니다.",
  },
] as const;

export type CategoryId = (typeof categories)[number]["id"];

export const getCategory = (id: CategoryId) =>
  categories.find(category => category.id === id)!;
