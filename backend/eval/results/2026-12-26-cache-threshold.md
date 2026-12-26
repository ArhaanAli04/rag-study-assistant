# Semantic cache threshold — 2026-12-26

`cache_pairs_v1.jsonl`: 27 same-intent, 43 different-intent, 10 context-dependent pairs, written by Claude, labels reviewed by the owner.

**Embedding path:** `EmbeddingService.embed_texts` on the raw question (gemini-embedding-001, 3072 dimensions), exactly what `SemanticCache.lookup` and `store` do. No normalization of the text first (retrieval's own query embedding lower-cases and strips punctuation; the cache doesn't).

## Result

- Highest different-intent similarity: **0.9793** (d-16). Threshold = that + 0.01 = **0.9893**.
- Recall at that threshold: **0 of 27 same-intent pairs (0.00)**. Stop rule (below 0.20): **triggered**.
- False hits: 0 of 43 by construction. Rule of three: the true rate on questions like these could still be up to about 3 / 43 = 7.0% (95%), and the threshold was chosen on these same pairs.

| Threshold | Same-intent caught (recall) | False hits | Precision |
|---|---|---|---|
| 0.80 | 24 / 27 (0.89) | 27 / 43 | 0.471 |
| 0.82 | 22 / 27 (0.81) | 21 / 43 | 0.512 |
| 0.84 | 15 / 27 (0.56) | 15 / 43 | 0.500 |
| 0.86 | 11 / 27 (0.41) | 9 / 43 | 0.550 |
| 0.88 | 7 / 27 (0.26) | 8 / 43 | 0.467 |
| 0.90 | 5 / 27 (0.19) | 6 / 43 | 0.455 |
| 0.92 (today) | 5 / 27 (0.19) | 5 / 43 | 0.500 |
| 0.94 | 3 / 27 (0.11) | 2 / 43 | 0.600 |
| 0.95 | 2 / 27 (0.07) | 2 / 43 | 0.500 |
| 0.96 | 1 / 27 (0.04) | 1 / 43 | 0.500 |
| 0.97 | 1 / 27 (0.04) | 1 / 43 | 0.500 |
| 0.98 | 0 / 27 (0.00) | 0 / 43 | – |
| 0.99 | 0 / 27 (0.00) | 0 / 43 | – |
| **0.9893 (chosen)** | 0 / 27 (0.00) | 0 / 43 | – |

Precision here depends on this set's mix of pairs, not on real traffic: compare rows, don't quote it.

## Context-dependent follow-ups

0 of 10 would hit at the chosen threshold, each with an answer about another topic. Only skipping turns with history prevents that.

| Cosine | Pair | A (stored) | B (asked later) |
|---|---|---|---|
| 0.984 | c-02 | What are its disadvantages? | what are its disadvantages |
| 0.983 | c-07 | Which one is better? | which one is better |
| 0.978 | c-05 | Why? | why? |
| 0.960 | c-01 | Give me an example. | give me an example |
| 0.944 | c-06 | Can you explain the second point more? | explain the second point in more detail |
| 0.935 | c-03 | Explain that in simpler words. | explain that in simple words |
| 0.930 | c-09 | Summarize what we discussed. | summarize our discussion |
| 0.915 | c-04 | How does it work? | how does it work |
| 0.868 | c-10 | Write code for it. | write the code for this |
| 0.844 | c-08 | Give me the formula. | what is the formula |

## Most similar different-intent pairs

| Cosine | Pair | A (stored) | B (asked later) |
|---|---|---|---|
| 0.979 | d-16 | When should I use a GRU instead of an LSTM? | When should I use an LSTM instead of a GRU? |
| 0.954 | d-26 | Is deep learning always better than classical machine learning? | Is deep learning never better than classical machine learning? |
| 0.939 | d-28 | What is the speedup with 4 processors if 20% of the program is serial? | What is the speedup with 8 processors if 20% of the program is serial? |
| 0.934 | d-27 | Which activation functions cause vanishing gradients? | Which activation functions do not cause vanishing gradients? |
| 0.927 | d-29 | What is the speedup if 10% of the program is serial? | What is the speedup if 50% of the program is serial? |
| 0.903 | d-05 | How does an LSTM work? | What is an LSTM? |
| 0.885 | d-31 | Explain question 4 of the assignment. | Explain question 5 of the assignment. |
| 0.883 | d-04 | What are the advantages of LSTMs? | What are the applications of LSTMs? |
| 0.872 | d-01 | What is the initial operation performed inside an LSTM cell? | What are the three main operations performed by an LSTM cell? |
| 0.857 | d-22 | What is the forward pass? | What is the backward pass? |
| 0.855 | s-04 | How does Spark differ from Hadoop MapReduce? | why is spark faster than hadoop |
| 0.854 | d-06 | What is Amdahl's law? | Give a worked example of Amdahl's law. |

## Same-intent pairs, most similar first

| Cosine | Pair | A (stored) | B (asked later) |
|---|---|---|---|
| 0.974 | s-28 | What is stemming? | can you tell me what stemming is |
| 0.956 | s-01 | Which of LSTM and GRU trains faster? | is gru quicker to train than lstm |
| 0.949 | s-18 | What does Amdahl's law say? | state amdahl's law |
| 0.935 | s-22 | What are the three gates of an LSTM? | name the lstm gates |
| 0.924 | s-06 | What makes Apache Spark perform better than Hadoop when analyzing live Twitter feeds? | spark better than hadoop for twitter streaming? why |
| 0.890 | s-21 | What is tokenization in NLP? | meaning of tokenization in natural language processing |
| 0.887 | s-03 | Explain the bias-variance trade-off. | what is the bias variance tradeoff in simple words |
| 0.880 | s-10 | How does the SIMT computing model differ from standard SIMD in terms of execution? | simd vs simt diff |
| 0.871 | s-27 | What is cache coherence? | explain the cache coherence problem |
| 0.864 | s-24 | How does proof of work secure Bitcoin? | how does pow keep bitcoin safe |
| 0.861 | s-11 | What is gradient descent? | what is gradient descent |
| 0.847 | s-23 | Why do we scale features before training? | what is the point of feature scaling |
| 0.845 | s-26 | What is the difference between hot and cold wallets? | cold wallet vs hot wallet difference |
| 0.843 | s-07 | How do you extract lemmas using the SpaCy library in Python? | lemmatize text using spacy code |
| 0.842 | s-08 | How does an idle processor acquire more work in the decentralized load-balancing approach? | how does an idle processor steal work from others |
| 0.830 | s-16 | How does k-fold cross-validation work? | explain k fold cross validation |
| 0.829 | s-19 | What is the UTXO model in Bitcoin? | wat is utxo in btc |
| 0.828 | s-25 | What is the difference between supervised and unsupervised learning? | supervised vs unsupervised learning |
| 0.828 | s-30 | Summarize the chapter on recurrent neural networks. | give me a summary of the rnn chapter |
| 0.826 | s-12 | What is gradient descent? | explain gradient descent |
| 0.823 | s-13 | What is gradient descent? | waht is gradeint descent |
| 0.821 | s-20 | What is a deadlock? | what does deadlock mean in operating systems |
| 0.815 | s-14 | What is a confusion matrix? | explain confusion matrix pls |
| 0.813 | s-17 | What is a smart contract? | define smart contract |
| 0.800 | s-15 | What is the vanishing gradient problem? | why do gradients vanish in rnns |
| 0.752 | s-05 | What are the advantages of blockchain? | why would anyone use a blockchain |
| 0.728 | s-09 | Which early inventor created a mechanical calculating machine in 1642 that could perform basic arithmetic? | who made the first mechanical calculator |
