"use strict";
const walk = document.createTreeWalker($("#main"), NodeFilter.SHOW_TEXT);
while (walk.nextNode()) walk.currentNode.data = walk.currentNode.data.replaceAll("{BASE}", location.origin);
