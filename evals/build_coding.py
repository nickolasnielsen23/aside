"""Builds questions_coding.jsonl (+ screens). Run: .venv/bin/python evals/build_coding.py"""
import json, random, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
from build_questions import render, HERE
random.seed(7)
Q = []
INTRO = "[them] Go ahead and use whatever tools you like in this round, including an AI assistant. I care about how you reason.\n"
def add(id, category, transcript, key_points, screen_text, title, mode="screen", tests=None, followups=None, context=None, typed=None, theme="dark"):
    it = dict(id=id, category=category, mode=mode, code=True, noisy=False, transcript=(INTRO + transcript).strip(), key_points=key_points,
              screen_text=screen_text, image=render(id, screen_text, theme, title))
    if tests: it["tests"] = tests
    if followups: it["followups"] = followups
    if context: it["context"] = context
    if typed: it["typed"] = typed
    Q.append(it)

def func_tests(func, ref, inputs, cmp=None, **kw):
    cases = []
    for a in inputs:
        c = dict(args=list(a), expected=ref(*json.loads(json.dumps(a))))
        if cmp: c["cmp"] = cmp
        cases.append(c)
    return dict(kind="func", func=func, cases=cases, **kw)

# ---- references ----
def lsnr(s):
    seen, l, best = {}, 0, 0
    for r, ch in enumerate(s):
        if ch in seen and seen[ch] >= l: l = seen[ch] + 1
        seen[ch] = r; best = max(best, r - l + 1)
    return best
def rot(nums, t): return nums.index(t) if t in nums else -1
def pes(nums):
    out = []
    for i in range(len(nums)):
        p = 1
        for j, x in enumerate(nums):
            if j != i: p *= x
        out.append(p)
    return out
def islands(g):
    g = [r[:] for r in g]; n = 0
    for i in range(len(g)):
        for j in range(len(g[0])):
            if g[i][j] == "1":
                n += 1; st = [(i, j)]
                while st:
                    a, b = st.pop()
                    if 0 <= a < len(g) and 0 <= b < len(g[0]) and g[a][b] == "1":
                        g[a][b] = "0"; st += [(a+1, b), (a-1, b), (a, b+1), (a, b-1)]
    return n
def coin(coins, amt):
    dp = [0] + [10**9] * amt
    for a in range(1, amt + 1):
        for c in coins:
            if c <= a: dp[a] = min(dp[a], dp[a-c] + 1)
    return dp[amt] if dp[amt] < 10**9 else -1
def med(a, b):
    m = sorted(a + b); n = len(m)
    return float(m[n//2]) if n % 2 else (m[n//2-1] + m[n//2]) / 2
def trap(h):
    t = 0
    for i in range(len(h)):
        t += max(0, min(max(h[:i+1]), max(h[i:])) - h[i])
    return t

# 1
add("cx01", "code_medium", """
[them] Here's the first problem. Strings, should be quick.
[me] Okay, let me read it.
[them] Walk me through your approach and then code it up.""",
 ["Sliding window with set or map of last-seen index; shrink/jump left on repeat", "O(n) time, O(min(n, alphabet)) space", "Edge cases: empty string, all same chars, repeated char outside current window (use max/condition when using last-seen index)", "Complete Python code with def lengthOfLongestSubstring(self-less) function"],
 """Longest Substring Without Repeating Characters   [Medium]

Given a string `s`, return the length of the longest substring that contains
no repeated characters.

Example 1:  s = "abcabcbb"   ->   3     ("abc")
Example 2:  s = "bbbbb"      ->   1
Example 3:  s = "pwwkew"     ->   3     ("wke")

Constraints: 0 <= s.length <= 5 * 10^4

def lengthOfLongestSubstring(s: str) -> int:""", "longest_substring.py",
 tests=func_tests("lengthOfLongestSubstring", lsnr, [("abcabcbb",), ("bbbbb",), ("pwwkew",), ("",), ("abba",), ("dvdf",), ("tmmzuxt",), ("a",)]),
 followups=[dict(mode="ask", transcript_add="[them] Nice. Now what if the input isn't a string in memory but a stream of characters arriving one at a time? Does your approach change?",
   note="stream follow-up", key_points=["Sliding window already works online: process each char once, keep window state (last-seen map/set) and a running best", "Memory bounded by alphabet/window size, not the stream length", "Builds on previous answer; may show a generator/class with push(char)"])])
# 2
add("cx02", "code_medium", """
[them] Searching problem. Sorted array but someone rotated it.
[me] Like a pivot somewhere?
[them] Yeah. Needs to be log n. What's your approach?""",
 ["Modified binary search: at each step one half is sorted; check if target lies in sorted half, else go to the other", "O(log n) time, O(1) space", "Edge cases: single element, not found (-1), no rotation", "Complete Python code"],
 """Search in Rotated Sorted Array   [Medium]

An ascending array of DISTINCT integers was rotated at an unknown pivot, e.g.
[0,1,2,4,5,6,7] might become [4,5,6,7,0,1,2].

Given the rotated array `nums` and an integer `target`, return the index of
`target`, or -1 if it is not present. You must write an algorithm with
O(log n) runtime complexity.

Example:  nums = [4,5,6,7,0,1,2], target = 0   ->   4

def search(nums: list[int], target: int) -> int:""", "rotated_search.py",
 tests=func_tests("search", rot, [([4,5,6,7,0,1,2],0), ([4,5,6,7,0,1,2],3), ([1],0), ([1],1), ([3,1],1), ([5,1,3],5), ([1,2,3,4,5],4), ([6,7,0,1,2,4,5],7), ([2,3,4,5,1],1)]),
 followups=[dict(mode="ask", transcript_add="[them] Good. What if the array can contain duplicates? What breaks?",
   note="duplicates follow-up", key_points=["With duplicates, when nums[lo]==nums[mid]==nums[hi] you can't tell which half is sorted; shrink lo++ and hi-- (or just one)", "Worst case degrades to O(n) (e.g. all equal except one)", "Average still ~log n"])])
# 3
add("cx03", "code_medium", """
[them] Array problem, no division allowed.
[me] Division would be the obvious route.
[them] Right, so what do you do instead?""",
 ["Prefix products and suffix products (two passes), result[i] = prefix[i-1]*suffix[i+1]", "O(n) time; O(1) extra space if output array reused for prefix then multiply running suffix", "Edge cases: zeros, negative numbers, length 2", "Complete Python code"],
 """Product of Array Except Self   [Medium]

Given an integer array `nums`, return an array `answer` such that answer[i]
is the product of all the elements of `nums` except nums[i].

You must write an algorithm that runs in O(n) time and WITHOUT using the
division operation.

Example:  nums = [1,2,3,4]    ->   [24,12,8,6]
          nums = [-1,1,0,-3,3] ->  [0,0,9,0,0]

def productExceptSelf(nums: list[int]) -> list[int]:""", "product_except_self.py",
 tests=func_tests("productExceptSelf", pes, [([1,2,3,4],), ([-1,1,0,-3,3],), ([2,3],), ([0,0],), ([5,0,2],), ([1,1,1,1,1],), ([-2,4,-3],)]),
 followups=[dict(mode="ask", transcript_add="[them] Can you do it in O(1) extra space, not counting the output array?",
   note="O(1) space follow-up", key_points=["Write prefix products into the output array, then sweep right-to-left with a running suffix variable multiplying in place", "O(1) extra space excluding output", "Builds on previous answer"])])
# 4
add("cx04", "code_medium", """
[them] Grid problem now. Count the groups of land.
[me] Four-directional connectivity?
[them] Yes. How would you do it and what's the cost?""",
 ["DFS/BFS flood fill from each unvisited land cell, mark visited (or sink) and count components", "O(m*n) time; O(m*n) worst-case recursion/queue space (or union-find)", "Edge cases: empty grid, all water, all land; recursion depth in Python on large grids", "Complete Python code; cells are the strings '1' and '0'"],
 """Number of Islands   [Medium]

Given an m x n grid of the characters "1" (land) and "0" (water), return
the number of islands. An island is formed by connecting adjacent land cells
horizontally or vertically. Assume all four edges are surrounded by water.

Example:
  grid = [["1","1","0","0","0"],
          ["1","1","0","0","0"],
          ["0","0","1","0","0"],
          ["0","0","0","1","1"]]        ->   3

def numIslands(grid: list[list[str]]) -> int:""", "number_of_islands.py",
 tests=func_tests("numIslands", islands, [([["1","1","0","0","0"],["1","1","0","0","0"],["0","0","1","0","0"],["0","0","0","1","1"]],), ([["0"]],), ([["1"]],), ([["1","0","1"],["0","1","0"],["1","0","1"]],), ([["1","1","1"],["1","0","1"],["1","1","1"]],), ([["0","0"],["0","0"]],)]))
# 5
add("cx05", "code_medium", """
[them] Money problem. Fewest coins.
[me] Is greedy okay here?
[them] Think about it, then tell me and code it.""",
 ["Greedy fails for arbitrary denominations (e.g. coins [1,3,4], amount 6: greedy 4+1+1=3 coins vs optimal 3+3=2)", "DP: dp[a] = min(dp[a-c]+1); O(amount * len(coins)) time, O(amount) space", "Edge cases: amount 0 -> 0, impossible -> -1", "Complete Python code"],
 """Coin Change   [Medium]

You are given an integer array `coins` of distinct denominations and an
integer `amount`. Return the fewest number of coins needed to make up that
amount. If it cannot be made up, return -1. You have an infinite supply of
each coin. If amount is 0, return 0.

Example:  coins = [1,2,5], amount = 11   ->   3     (5 + 5 + 1)
          coins = [2],     amount = 3    ->   -1

def coinChange(coins: list[int], amount: int) -> int:""", "coin_change.py",
 tests=func_tests("coinChange", coin, [([1,2,5],11), ([2],3), ([1],0), ([1,3,4],6), ([186,419,83,408],6249), ([2,5,10,1],27), ([5],5), ([3,7],11)]))
# 6
add("cx06", "code_hard", """
[them] This one is a hard. Two sorted arrays and a median.
[me] And it has a log requirement.
[them] Yep. Explain the approach first, I don't want to see O(n) merge.""",
 ["Binary search a partition on the shorter array so left halves have (m+n+1)//2 elements and maxLeft <= minRight on both sides", "O(log(min(m,n))) time, O(1) space", "Handle even/odd total, empty array, use +/-infinity sentinels", "Complete Python code returning float"],
 """Median of Two Sorted Arrays   [Hard]

Given two sorted arrays `nums1` and `nums2` of sizes m and n, return the
median of the two sorted arrays. The overall run time complexity must be
O(log (m+n)).

Example 1:  nums1 = [1,3],  nums2 = [2]      ->   2.0
Example 2:  nums1 = [1,2],  nums2 = [3,4]    ->   2.5

Constraints: 0 <= m, n <= 1000;  m + n >= 1

def findMedianSortedArrays(nums1: list[int], nums2: list[int]) -> float:""", "median_two_sorted.py",
 tests=func_tests("findMedianSortedArrays", med, [([1,3],[2]), ([1,2],[3,4]), ([],[1]), ([2],[]), ([0,0],[0,0]), ([1,2,3,4,5],[6,7,8]), ([-5,3,6,12,15],[-12,-10,-6,-3,4,10]), ([1],[2,3,4,5,6])], cmp="float"))
# 7
add("cx07", "code_hard", """
[them] Elevation heights, how much water gets trapped after rain.
[me] I've seen this one.
[them] Great, give me the best solution you can.""",
 ["Water above i = min(maxLeft, maxRight) - height[i]; naive/prefix-suffix arrays O(n) space", "Two-pointer: move the side with the smaller max, accumulate; O(n) time, O(1) space", "Edge cases: fewer than 3 bars, monotonic heights -> 0", "Complete Python code"],
 """Trapping Rain Water   [Hard]

Given n non-negative integers representing an elevation map where the width
of each bar is 1, compute how much water it can trap after raining.

Example:  height = [0,1,0,2,1,0,1,3,2,1,2,1]   ->   6
          height = [4,2,0,3,2,5]                 ->   9

def trap(height: list[int]) -> int:""", "trapping_rain_water.py",
 tests=func_tests("trap", trap, [([0,1,0,2,1,0,1,3,2,1,2,1],), ([4,2,0,3,2,5],), ([],), ([3],), ([1,2,3],), ([3,0,3],), ([5,4,1,2],), ([2,0,2,0,2],)]),
 followups=[dict(mode="ask", transcript_add="[them] Okay, you used extra arrays I think? Can you drop that to constant space?",
   note="O(1) space", key_points=["Two pointers with leftMax and rightMax; process the lower side", "O(n) time, O(1) space", "Builds on previous answer"])])
# 8
MW = [("ADOBECODEBANC","ABC"),("a","a"),("a","aa"),("ab","b"),("aabdec","abc"),("xyzabcxyz","zax"),("bba","ab")]
def mw(s, t):
    from collections import Counter
    best = ""
    for i in range(len(s)):
        for j in range(i + 1, len(s) + 1):
            if not (Counter(t) - Counter(s[i:j])) and (not best or j - i < len(best)): best = s[i:j]
    return best
add("cx08", "code_hard", """
[them] Last problem, it's a hard one. Take your time.
[me] Substring covering a set of letters?
[them] Yeah, with multiplicity. Approach and complexity first.""",
 ["Sliding window with counts of needed chars and a 'formed/missing' counter; expand right until valid, shrink left while valid, track min window", "O(|s| + |t|) time, O(alphabet) space", "Multiplicity matters (t='aa'), no valid window -> empty string", "Complete Python code"],
 """Minimum Window Substring   [Hard]

Given two strings `s` and `t`, return the minimum window substring of `s`
such that every character in `t` (including duplicates) is included in the
window. If there is no such substring, return the empty string "".
The test data guarantees the answer is unique.

Example:  s = "ADOBECODEBANC", t = "ABC"   ->   "BANC"
          s = "a", t = "aa"                ->   ""

def minWindow(s: str, t: str) -> str:""", "min_window.py",
 tests=func_tests("minWindow", mw, MW))
# 9 debugging
add("cx09", "code_debug", """
[them] This code is crashing on the sample input and I can't see why.
[me] I'll look at the trace on the screen.
[them] What's wrong and what's the fix?""",
 ["Off-by-one: range(1, len(nums)+1) goes out of bounds; should be range(1, len(nums))", "Explains why the IndexError occurs at nums[i] on the last iteration", "Gives corrected code; (Kadane's algorithm, O(n)/O(1))"],
 """def max_subarray(nums):
    best = cur = nums[0]
    for i in range(1, len(nums) + 1):
        cur = max(nums[i], cur + nums[i])
        best = max(best, cur)
    return best

print(max_subarray([-2, 1, -3, 4, -1, 2, 1, -5, 4]))   # expected 6

$ python max_subarray.py
Traceback (most recent call last):
  File "max_subarray.py", line 8, in <module>
    print(max_subarray([-2, 1, -3, 4, -1, 2, 1, -5, 4]))
  File "max_subarray.py", line 4, in max_subarray
    cur = max(nums[i], cur + nums[i])
IndexError: list index out of range""", "max_subarray.py - terminal")
# 10
add("cx10", "code_debug", """
[them] My test is failing, it's like all the rows change at once.
[me] Let me see what's on the screen.
[them] What's the bug?""",
 ["[[0]*n]*m creates m references to the SAME inner list (aliasing), so mutating one row mutates all", "Fix: [[0]*n for _ in range(m)]", "Explains why [0]*n itself is fine (immutables)"],
 """def make_grid(m, n):
    return [[0] * n] * m

grid = make_grid(3, 3)
grid[0][0] = 1
print(grid)

# expected: [[1, 0, 0], [0, 0, 0], [0, 0, 0]]
# actual:   [[1, 0, 0], [1, 0, 0], [1, 0, 0]]

FAILED test_grid.py::test_set_cell - AssertionError""", "grid.py - pytest")
# 11
add("cx11", "code_partial", """
[them] I got this far on course scheduling but I'm stuck on the loop body.
[me] It's on the screen. What should I write next?
[them] Tell me what comes next and why.""",
 ["Next: increment taken; for each neighbor of node, decrement indegree and enqueue if it reaches 0 (Kahn's algorithm)", "After loop: return taken == num_courses (all courses processed => no cycle)", "Complexity O(V+E) time and space; mentions cycle detection meaning"],
 """from collections import defaultdict, deque

# Can all courses be finished? prerequisites[i] = [course, pre]
def can_finish(num_courses, prerequisites):
    graph = defaultdict(list)
    indeg = [0] * num_courses
    for course, pre in prerequisites:
        graph[pre].append(course)
        indeg[course] += 1

    queue = deque(i for i in range(num_courses) if indeg[i] == 0)
    taken = 0
    while queue:
        node = queue.popleft()
        # TODO: ???

    return ???""", "course_schedule.py")
# 12
add("cx12", "code_partial", """
[them] You said DP. Show me where you are.
[me] I've set the base cases on screen but I'm not sure about the recurrence.
[them] Right, what's the transition?""",
 ["dp[i] = max(dp[i-1], dp[i-2] + nums[i])", "return dp[-1]", "Can reduce to O(1) space with two variables; edge cases like length 1 (already handled) / empty list (would raise IndexError on nums[0])"],
 """def rob(nums):
    # max money without robbing two adjacent houses
    if len(nums) == 1:
        return nums[0]
    dp = [0] * len(nums)
    dp[0] = nums[0]
    dp[1] = max(nums[0], nums[1])
    for i in range(2, len(nums)):
        dp[i] = ???
    return ???""", "house_robber.py")
# 13
add("cx13", "code_complexity", """
[them] So what's the complexity of this function?
[me] There's a while inside a for, so I'd say quadratic.
[them] Is that right? Explain.""",
 ["O(n) time, amortized: left only moves forward and each index is added/removed at most once (2n operations)", "O(1) extra space", "The nested while does not make it O(n^2); sliding window"],
 """def longest_window(nums, k):
    # nums: non-negative integers
    left = 0
    total = 0
    best = 0
    for right in range(len(nums)):
        total += nums[right]
        while total > k and left <= right:
            total -= nums[left]
            left += 1
        best = max(best, right - left + 1)
    return best""", "window.py")
# 14
add("cx14", "code_sql", """
[them] Last part is SQL. Show me the highest earner in each department.
[me] What about ties?
[them] Good question, handle them. What's your query?""",
 ["Join employees to departments; use RANK()/DENSE_RANK() OVER (PARTITION BY dept ORDER BY salary DESC) = 1 (or salary = (SELECT MAX(salary) ... same dept))", "Ties return all top earners; RANK/subquery rather than LIMIT 1/ROW_NUMBER", "Valid SQL returning department name, employee name, salary"],
 """Table: Employee                        Table: Department
+--------+---------+--------+---------+   +--------+------------+
| id     | name    | salary | dept_id |   | id     | name       |
+--------+---------+--------+---------+   +--------+------------+
| 1      | Joe     | 70000  | 1       |   | 1      | IT         |
| 2      | Jim     | 90000  | 1       |   | 2      | Sales      |
| 3      | Henry   | 80000  | 2       |   +--------+------------+
| 4      | Sam     | 60000  | 2       |
| 5      | Max     | 90000  | 1       |   Return the department name, employee name
+--------+---------+--------+---------+   and salary of the highest earner(s) in
                                          each department (include ties).""", "highest_earners.sql")
# 15
add("cx15", "code_java", """
[them] Group the words that are anagrams of each other.
[me] Same letters in different order.
[them] Right. Walk me through it and write it.""",
 ["Uses Java (context says the interview language is Java), not Python", "Key = sorted characters (or 26-count signature); HashMap<String, List<String>>; return new ArrayList<>(map.values())", "Time O(n * k log k) (sort key) or O(n*k) with count key; space O(n*k)", "Complete Java method with signature List<List<String>> groupAnagrams(String[] strs)"],
 """Group Anagrams   [Medium]

Given an array of strings `strs`, group the anagrams together. You can return
the answer in any order.

Example:  strs = ["eat","tea","tan","ate","nat","bat"]
   ->  [["bat"],["nat","tan"],["ate","eat","tea"]]

Constraints: 1 <= strs.length <= 10^4,  0 <= strs[i].length <= 100""", "GroupAnagrams.java",
 context="Interview language: Java.")
# 16
add("cx16", "code_cpp", """
[them] Find the kth largest element in an unsorted array.
[me] Can I sort it?
[them] You can, but I want to hear about better options.""",
 ["Uses C++ (context says the interview language is C++), not Python", "Min-heap of size k (priority_queue<int, vector<int>, greater<int>>) O(n log k) time O(k) space; or nth_element/quickselect O(n) average", "Sorting is O(n log n); mention edge cases k=1, k=n, duplicates count separately", "Complete C++ function int findKthLargest(vector<int>& nums, int k)"],
 """Kth Largest Element in an Array   [Medium]

Given an integer array `nums` and an integer `k`, return the kth largest
element in the array. Note that it is the kth largest in sorted order, not
the kth distinct element.

Example:  nums = [3,2,1,5,6,4], k = 2   ->   5
          nums = [3,2,3,1,2,4,5,5,6], k = 4   ->   4

Constraints: 1 <= k <= nums.length <= 10^5""", "kth_largest.cpp",
 context="Interview language: C++ (use C++17 and the standard library).")

with open(HERE / "questions_coding.jsonl", "w") as f:
    for q in Q: f.write(json.dumps(q) + "\n")
print(len(Q), "items;", sum(1 for q in Q if q.get("tests")), "with tests;", sum(len(q["tests"]["cases"]) for q in Q if q.get("tests")), "cases")
