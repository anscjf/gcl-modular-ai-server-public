/** Parse explicit Korean/decimal coordinates locally; ordinary place names stay geocoding queries. */
export function coordinateInput(text){
 const input=String(text||'').trim();
 const plain=input.match(/^\s*(\d{2}(?:\.\d+)?)\s*[,，/]\s*(\d{3}(?:\.\d+)?)\s*$/);
 const labelled=input.match(/(?:위도|북위)\s*[:：]?\s*(\d{2}(?:\.\d+)?)\s*°?\s*[,，/]?\s*(?:경도|동경)\s*[:：]?\s*(\d{3}(?:\.\d+)?)\s*°?\s*$/);
 const match=plain||labelled;if(!match)return null;
 const latitude=Number(match[1]),longitude=Number(match[2]);
 if(latitude<33||latitude>39||longitude<124||longitude>132)throw Error('지원 지역의 좌표 입력 필요 · 위도 33–39°, 경도 124–132°');
 return{latitude,longitude};
}
